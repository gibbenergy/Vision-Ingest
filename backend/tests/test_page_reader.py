"""Which parts of a page are read, and how. The two models themselves aren't used here."""
import cv2
import numpy as np
import pytest

import page_reader
from page_reader import PageReader, Part, cut_out, in_groups, make_part, without_code_marks, without_repeats


def part(kind, left, top, right, bottom):
    return Part(kind, (left, top, right, bottom), np.float32([[left, top], [right, top], [right, bottom], [left, bottom]]))


@pytest.fixture
def reader():
    """A PageReader without its models. `found` are the parts of the page, and every part is read as its kind."""
    reader = PageReader.__new__(PageReader)
    reader.found, reader.groups, reader.pages = [], [], []

    def find_parts(page):
        reader.pages.append(page.shape)
        return reader.found

    def read_parts(parts, stopped):
        reader.groups.append([kind for kind, _ in parts])
        return [f"[{kind}]" for kind, _ in parts]

    reader._find_parts, reader._read_parts = find_parts, read_parts
    return reader


def test_a_part_inside_a_larger_one_is_not_read_twice():
    table, cell, title = part("table", 0, 100, 500, 400), part("text", 10, 110, 90, 130), part("doc_title", 0, 0, 500, 50)
    assert without_repeats([title, cell, table]) == [title, table]


def test_of_two_equal_parts_one_is_kept():
    first, second = part("text", 0, 0, 100, 20), part("footer", 0, 0, 100, 20)
    assert without_repeats([first, second]) == [first]


def test_parts_that_only_touch_are_both_kept():
    above, below = part("text", 0, 0, 100, 30), part("text", 0, 25, 100, 60)
    assert without_repeats([above, below]) == [above, below]


def test_the_next_line_is_painted_over():
    """On a slanted photo, a plain rectangle around a line would contain slices of the lines next to it."""
    page = np.full((200, 400, 3), 230, np.uint8)
    cv2.line(page, (20, 40), (380, 100), (0, 0, 0), 3)  # the line that is cut out
    cv2.line(page, (20, 90), (380, 150), (0, 0, 255), 3)  # the next one, in red
    slanted = Part("text", (20, 30, 380, 110), np.float32([[20, 30], [380, 90], [380, 110], [20, 50]]))
    piece = cut_out(page, slanted)
    assert piece.shape == (91, 371, 3)
    assert (piece == 0).all(axis=2).sum() > 900, "the line itself is still there"
    assert not (piece == (0, 0, 255)).all(axis=2).any(), "a slice of the next line got in"
    assert (page == (0, 0, 255)).all(axis=2).any(), "the page itself is unchanged"


def test_a_part_outside_the_page_is_left_out(reader):
    """The real model stops with an error when it gets an empty picture."""
    reader.found = [part("table", 900, 900, 950, 950), part("text", 0, 0, 90, 30), part("text", -80, 10, -20, 40)]
    assert reader.read(np.full((200, 200, 3), 255, np.uint8)) == "[text]"
    assert reader.groups == [["text"]]


@pytest.mark.parametrize("turned", [False, True])
def test_a_long_thin_part_gets_more_paper(turned):
    """The real model refuses pictures that are more than 200 times as long as they are high."""
    page = np.full((60, 3000, 3), 230, np.uint8)
    cv2.line(page, (30, 30), (2970, 30), (0, 0, 0), 2)
    strip = part("text", 20, 29, 2980, 31)
    if turned:
        page, strip = page.transpose(1, 0, 2).copy(), part("text", 29, 20, 31, 2980)
    piece = cut_out(page, strip)
    assert max(piece.shape[:2]) / min(piece.shape[:2]) <= page_reader.THINNEST_PART
    assert (piece == 0).all(axis=2).sum() > 5000, "the line is still there"
    assert set(np.unique(piece)) == {0, 230}, "the rest has the colour of the paper"


@pytest.mark.parametrize("outline", [None, [], [(10, 10), (20, 10)]])
def test_without_an_outline_the_part_is_a_rectangle(outline):
    made = make_part("text", [10.0, 20.0, 50.0, 40.0], outline)
    assert made.outline.tolist() == [[10, 20], [50, 20], [50, 40], [10, 40]]


@pytest.mark.parametrize("answer, text", [
    ("```markdown\n\n```", ""),
    ("```markdown\nTotal: 5\n```", "Total: 5"),
    ("```\nTotal: 5\n```\n", "Total: 5"),
    (" Total: 5\nUse ``` for code", "Total: 5\nUse ``` for code"),
])
def test_code_marks_around_the_text_are_removed(answer, text):
    assert without_code_marks(answer) == text


def test_a_part_without_text_leaves_nothing_behind(reader):
    """Otherwise the message for a document without text wouldn't appear."""
    reader.found = [part("text", 0, 0, 90, 30)]
    reader._read_parts = lambda parts, stopped: ["```markdown\n\n```"]
    assert reader.read(np.full((200, 200, 3), 255, np.uint8)) == ""


@pytest.mark.parametrize("sizes, groups", [
    ([], []),
    ([10, 10, 10, 10], [[0, 1, 2], [3]]),
    ([1, 30, 1, 10], [[1], [3, 0, 2]]),  # every part counts as the largest one next to it
    ([99], [[0]]),  # too large for the limit, but it has to be read anyway
])
def test_parts_are_read_together_as_far_as_the_memory_allows(sizes, groups):
    assert in_groups(sizes, 30) == groups


def test_the_text_keeps_the_order_of_the_page(reader, monkeypatch):
    monkeypatch.setattr(page_reader, "READ_TOGETHER", 20_000)
    reader.found = [part("doc_title", 0, 0, 50, 20), part("table", 0, 30, 200, 130), part("paragraph_title", 0, 140, 60, 160), part("text", 0, 170, 90, 199)]
    assert reader.read(np.full((200, 200, 3), 255, np.uint8)) == "# [doc_title]\n\n[table]\n\n## [paragraph_title]\n\n[text]"
    assert len(reader.groups) == 2, "the large table is read by itself"


def test_an_empty_page_has_no_text(reader):
    assert reader.read(np.full((200, 200, 3), 255, np.uint8)) == ""
    assert reader.groups == []


def test_stop_leaves_the_rest_of_the_page_unread(reader, monkeypatch):
    monkeypatch.setattr(page_reader, "READ_TOGETHER", 1)
    reader.found = [part("text", 0, y, 100, y + 20) for y in (0, 40, 80)]
    reader.read(np.full((200, 200, 3), 255, np.uint8), stopped=lambda: len(reader.groups) == 1)
    assert len(reader.groups) == 1


def test_a_very_large_photo_is_made_smaller(reader):
    reader.read(np.zeros((6000, 8000, 3), np.uint8))
    height, width, _ = reader.pages[0]
    assert height * width <= page_reader.LARGEST_PAGE * 1.001 and abs(width / height - 4 / 3) < 0.01
