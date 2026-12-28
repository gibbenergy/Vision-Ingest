"""Test helpers: stand-ins for PyTorch, the OCR model, Ollama, and sample documents."""
import inspect
import json
import sys
import types
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


def install_fake_torch():
    """Install a minimal fake `torch` module if PyTorch is not installed."""
    if "torch" in sys.modules:
        return sys.modules["torch"]

    fake_torch = types.ModuleType("torch")
    fake_cuda = types.SimpleNamespace(
        is_available=lambda: False,
        empty_cache=lambda: None,
        get_device_name=lambda _idx=0: "FakeGPU",
        get_device_properties=lambda _idx=0: types.SimpleNamespace(total_memory=0),
        memory_allocated=lambda _idx=0: 0,
    )
    fake_torch.cuda = fake_cuda
    fake_torch.bfloat16 = "bfloat16"
    sys.modules["torch"] = fake_torch
    return fake_torch


def ensure_backend_importable():
    """Put backend/ on sys.path and provide a fake torch module."""
    install_fake_torch()
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)


class FakeOCRModel:
    """Stand-in for page_reader.PageReader. Set `reader` to decide what it reads."""

    def __init__(self, reader: Optional[Callable[[np.ndarray], str]] = None):
        self.reader = reader or (lambda page: "Text of the page")
        self.calls: list[tuple] = []  # the size of every page
        self.stopped = lambda: False

    def read(self, page: np.ndarray, stopped: Callable[[], bool]) -> str:
        self.calls.append(page.shape)
        self.stopped = stopped
        return self.reader(page)


def make_png_bytes(bgr: tuple[int, int, int] = (255, 255, 255), size: tuple[int, int] = (32, 32)) -> bytes:
    """Create a small valid PNG image in memory."""
    img = np.full((size[1], size[0], 3), bgr, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def make_pdf_bytes(pages: list[str] | None = None, page_colors: list[tuple[float, float, float]] | None = None) -> bytes:
    """Create a valid PDF in memory with optional text and distinct background colors per page."""
    texts = pages if pages is not None else ["Sample document text"]
    objects: list[bytes] = [b"", b""]  # 1: Catalog, 2: Pages

    def add(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids = []
    for idx, text in enumerate(texts):
        cmds = []
        if page_colors and idx < len(page_colors):
            r, g, b = page_colors[idx]
            cmds.append(f"{r:.3f} {g:.3f} {b:.3f} rg 0 0 200 200 re f")
        if text:
            cmds.append("0 0 0 rg BT /F1 12 Tf 14 TL 20 180 Td")
            for line_idx, line in enumerate(text.splitlines()):
                safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                cmds.append(f"({safe}) Tj" if line_idx == 0 else f"T* ({safe}) Tj")
            cmds.append("ET")
        stream = "\n".join(cmds).encode("latin-1")
        content_id = add(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
        page_id = add(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>".encode()
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode())
    return bytes(out)


def dominant_color(page: np.ndarray) -> str:
    """Classify a page as 'red', 'blue', or 'other' from its mean BGR pixel."""
    b, g, r = page.mean(axis=(0, 1))
    if r > b + 40:
        return "red"
    if b > r + 40:
        return "blue"
    return "other"


def use_ollama(monkeypatch, chat, version="0.40.26"):
    """Let `chat(**request)` answer instead of Ollama."""
    import llm_parser

    async def send(self, method, path, **request):
        if path == "/api/version":
            return {"version": version}
        answer = chat(**request)
        return await answer if inspect.isawaitable(answer) else answer
    monkeypatch.setattr(llm_parser.LLMParser, "_send", send)


def fake_ollama_chat_json(payload: dict):
    """Build a stand-in for `ollama.chat` that returns `payload` as JSON."""
    def _chat(**request):
        return {"message": {"content": json.dumps(payload)}}
    return _chat
