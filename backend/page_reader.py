"""Reads a page: PP-DocLayoutV3 finds its parts, such as titles and tables, and GLM-OCR reads each part."""
import math
import re
from pathlib import Path
from typing import Callable, NamedTuple

import cv2
import numpy as np
from loguru import logger

PICTURES = {"image", "header_image", "footer_image"}
HEADINGS = {"doc_title": "# ", "paragraph_title": "## "}

LARGEST_PAGE = 9_633_792  # pixels, the most GLM-OCR takes in at once. A larger page is made smaller first
READ_TOGETHER = 4_000_000  # pixels. Reading more parts together is faster, but needs more graphics memory
LONGEST_PART = 8192  # tokens. A full page of small print is about half of that
THINNEST_PART = 150  # times as long as it's high. GLM-OCR refuses to read anything over 200


class Part(NamedTuple):
    """One part of a page, such as a title, a paragraph or a table."""
    kind: str
    box: tuple[float, float, float, float]  # left, top, right, bottom
    outline: np.ndarray  # the corners of its exact shape, which isn't a rectangle on a photo

    @property
    def area(self) -> float:
        left, top, right, bottom = self.box
        return max(0.0, right - left) * max(0.0, bottom - top)


def make_part(kind: str, box: list[float], outline) -> Part:
    """In rare cases the layout model gives no outline, and then the part is a plain rectangle."""
    left, top, right, bottom = box
    if outline is None or len(outline) < 3:
        outline = [(left, top), (right, top), (right, bottom), (left, bottom)]
    return Part(kind, (left, top, right, bottom), np.float32(outline).reshape(-1, 2))


def without_repeats(parts: list[Part]) -> list[Part]:
    """Leave out parts that lie inside a larger one, so nothing is read twice."""
    def inside(part: Part, other: Part) -> bool:
        shared = Part("", (
            max(part.box[0], other.box[0]), max(part.box[1], other.box[1]),
            min(part.box[2], other.box[2]), min(part.box[3], other.box[3]),
        ), part.outline)
        return shared.area > 0.8 * part.area

    kept: list[int] = []
    for number in sorted(range(len(parts)), key=lambda n: -parts[n].area):
        if not any(inside(parts[number], parts[larger]) for larger in kept):
            kept.append(number)
    return [parts[number] for number in sorted(kept)]


def cut_out(page: np.ndarray, part: Part, margin: int = 5) -> np.ndarray:
    """Only this part of the page. Everything around it gets the colour of its paper.

    A plain rectangle would also contain slices of the next line, and the model reads those too.
    The result is empty if the part lies outside the page.
    """
    shape = np.zeros(page.shape[:2], np.uint8)
    cv2.fillPoly(shape, [np.round(part.outline).astype(np.int32)], 255)
    shape = cv2.dilate(shape, np.ones((2 * margin + 1, 2 * margin + 1), np.uint8))
    left, top, width, height = cv2.boundingRect(shape)
    if not width or not height:
        return page[:0, :0]
    piece = page[top:top + height, left:left + width].copy()
    around = shape[top:top + height, left:left + width] == 0
    paper = np.median(piece[~around], axis=0)
    piece[around] = paper
    more = math.ceil(max(width, height) / THINNEST_PART) - min(width, height)
    if more > 0:  # a long, thin strip gets more paper around it
        down, across = (more, 0) if height < width else (0, more)
        piece = cv2.copyMakeBorder(piece, 0, down, 0, across, cv2.BORDER_CONSTANT, value=paper.tolist())
    return piece


def in_groups(sizes: list[int], most: int) -> list[list[int]]:
    """Which parts to read together. Every part in a group takes as much memory as its largest one."""
    groups: list[list[int]] = []
    for number in sorted(range(len(sizes)), key=lambda n: -sizes[n]):
        if groups and sizes[groups[-1][0]] * (len(groups[-1]) + 1) <= most:
            groups[-1].append(number)
        else:
            groups.append([number])
    return groups


def without_code_marks(text: str) -> str:
    """GLM-OCR sometimes puts its text between ``` marks, even when there is nothing to read."""
    return re.sub(r"^```\w*\s*|\s*```$", "", text.strip()).strip()


class PageReader:
    """The two models. Making one loads them, which takes a few seconds."""

    def __init__(self, models: Path, device: str):
        from transformers import (
            AutoImageProcessor, AutoModelForObjectDetection, AutoProcessor, GlmOcrForConditionalGeneration,
        )
        import torch

        self.device = device
        layout, ocr = models / "pp-doclayout-v3", models / "glm-ocr"
        self._layout_input = AutoImageProcessor.from_pretrained(layout, local_files_only=True)
        self._layout = AutoModelForObjectDetection.from_pretrained(layout, local_files_only=True).to(device).eval()
        self._ocr_input = AutoProcessor.from_pretrained(ocr, local_files_only=True)
        self._ocr_input.tokenizer.padding_side = "left"  # needed to read several parts together
        self._ocr = GlmOcrForConditionalGeneration.from_pretrained(
            ocr, dtype=torch.bfloat16, local_files_only=True
        ).to(device).eval()

    def read(self, page: np.ndarray, stopped: Callable[[], bool] = lambda: False) -> str:
        """The text of a page, given as an OpenCV picture. Tables are written as HTML."""
        page = cv2.cvtColor(page, cv2.COLOR_BGR2RGB)
        scale = math.sqrt(LARGEST_PAGE / (page.shape[0] * page.shape[1]))
        if scale < 1:
            page = cv2.resize(page, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

        found = [(part, cut_out(page, part)) for part in self._find_parts(page)]
        found = [(part, piece) for part, piece in found if piece.size]
        parts, pieces = [part for part, _ in found], [piece for _, piece in found]
        texts = [""] * len(parts)
        for group in in_groups([piece.shape[0] * piece.shape[1] for piece in pieces], READ_TOGETHER):
            if stopped():
                break
            for number, text in zip(group, self._read_parts([(parts[n].kind, pieces[n]) for n in group], stopped)):
                texts[number] = without_code_marks(text)
        return "\n\n".join(HEADINGS.get(part.kind, "") + text for part, text in zip(parts, texts) if text)

    def _find_parts(self, page: np.ndarray) -> list[Part]:
        """The parts with text, in the order in which you would read them."""
        import torch

        with torch.inference_mode():
            found = self._layout(**self._layout_input(images=page, return_tensors="pt").to(self.device))
        found = self._layout_input.post_process_object_detection(
            found, threshold=0.3, target_sizes=[page.shape[:2]]
        )[0]
        parts = [
            make_part(self._layout.config.id2label[label.item()], box.tolist(), outline)
            for label, box, outline in zip(found["labels"], found["boxes"], found["polygon_points"])
        ]
        return without_repeats([part for part in parts if part.kind not in PICTURES])

    def _read_parts(self, parts: list[tuple[str, np.ndarray]], stopped: Callable[[], bool]) -> list[str]:
        import torch
        from transformers import StoppingCriteriaList

        questions = [[{"role": "user", "content": [
            {"type": "image", "image": piece},
            {"type": "text", "text": "Table Recognition:" if kind == "table" else "Text Recognition:"},
        ]}] for kind, piece in parts]
        given = self._ocr_input.apply_chat_template(
            questions, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt",
            processor_kwargs={"padding": True},
        ).to(self.device)
        given.pop("token_type_ids", None)

        def stop_now(tokens, _scores, **_):  # asked after every word, so Stop doesn't wait for the page
            return torch.full((tokens.shape[0],), stopped(), device=tokens.device)

        with torch.inference_mode():
            answers = self._ocr.generate(
                **given, max_new_tokens=LONGEST_PART, do_sample=False,
                stopping_criteria=StoppingCriteriaList([stop_now]),
            )[:, given["input_ids"].shape[1]:]
        if answers.shape[1] >= LONGEST_PART:
            logger.warning("Part of a page is too long, so the end of it is missing")
        return self._ocr_input.batch_decode(answers, skip_special_tokens=True)
