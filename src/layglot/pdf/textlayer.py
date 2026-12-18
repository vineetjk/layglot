"""Read the characters of a page's text layer with PDFium.

PDFium is fast (C++) and gives, for every character, its box, size, colour and
rotation, so labels turned 90 degrees along a wire are read like any other text.
Characters are joined into words here; words become lines and blocks in layout.py.
"""

from __future__ import annotations

import ctypes
import math
from dataclasses import dataclass, field

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from ..text import is_cjk
from .layout import Word


@dataclass
class PageText:
    width: float
    height: float
    left: float  # mediabox origin in user space
    bottom: float
    words: list[Word] = field(default_factory=list)
    images: list[tuple[float, float, float, float]] = field(default_factory=list)  # x0, top, x1, bottom
    chars: int = 0

    @property
    def char_count(self) -> int:
        return sum(len(w.text.strip()) for w in self.words)

    def image_coverage(self) -> float:
        area = self.width * self.height
        if area <= 0:
            return 0.0
        covered = sum((x1 - x0) * (b - t) for x0, t, x1, b in self.images)
        return min(1.0, covered / area)


def _angle_bucket(radians: float) -> int:
    # PDFium measures the angle clockwise; we use counter-clockwise like the PDF itself.
    deg = (-math.degrees(radians)) % 360
    return int(round(deg / 90.0)) % 4 * 90


def to_frame(angle: int, x0: float, top: float, x1: float, bottom: float) -> tuple[float, float, float, float]:
    """Page box (top-left coordinates) -> box in the text's own frame (u along the text, v down the line)."""
    if angle == 90:  # reads bottom to top; the glyph tops face left
        return (-bottom, x0, -top, x1)
    if angle == 270:  # reads top to bottom; the glyph tops face right
        return (top, -x1, bottom, -x0)
    if angle == 180:
        return (-x1, -bottom, -x0, -top)
    return (x0, top, x1, bottom)


def from_frame(angle: int, u0: float, v0: float, u1: float, v1: float) -> tuple[float, float, float, float]:
    """Inverse of to_frame."""
    if angle == 90:
        return (v0, -u1, v1, -u0)
    if angle == 270:
        return (-v1, u0, -v0, u1)
    if angle == 180:
        return (-u1, -v1, -u0, -v0)
    return (u0, v0, u1, v1)


def read_page(doc: pdfium.PdfDocument, index: int) -> PageText:
    page = doc[index]
    try:
        left, bottom, right, top = page.get_mediabox()
        width, height = right - left, top - bottom
        result = PageText(width=width, height=height, left=left, bottom=bottom)
        textpage = page.get_textpage()
        try:
            result.words = _words(textpage, left, top)
            result.chars = textpage.count_chars()
        finally:
            textpage.close()
        result.images = _images(page, left, top, width, height)
        return result
    finally:
        page.close()


def _words(textpage, left: float, top_edge: float) -> list[Word]:
    tp = textpage.raw
    n = raw.FPDFText_CountChars(tp)
    l, r, b, t = (ctypes.c_double() for _ in range(4))
    R, G, B, A = (ctypes.c_uint() for _ in range(4))
    words: list[Word] = []
    cur: dict | None = None

    def flush():
        nonlocal cur
        if cur and cur["text"].strip():
            u0, v0, u1, v1 = cur["box"]
            x0, tp_, x1, bt = from_frame(cur["angle"], u0, v0, u1, v1)
            words.append(
                Word(
                    x0=x0, top=tp_, x1=x1, bottom=bt, text=cur["text"], size=cur["size"],
                    bold=cur["bold"], color=cur["color"], angle=cur["angle"],
                )
            )
        cur = None

    for i in range(n):
        code = raw.FPDFText_GetUnicode(tp, i)
        if code == 0 or code == 0xFFFE:
            continue
        ch = chr(code)
        if ch in "\r\n" or ch.isspace():
            flush()
            continue
        if not raw.FPDFText_GetCharBox(tp, i, l, r, b, t):
            continue
        angle = _angle_bucket(raw.FPDFText_GetCharAngle(tp, i))
        x0, x1 = l.value - left, r.value - left
        top, bottom = top_edge - t.value, top_edge - b.value
        if x1 - x0 <= 0 and bottom - top <= 0:
            continue
        size = float(raw.FPDFText_GetFontSize(tp, i)) or (bottom - top)
        u0, v0, u1, v1 = to_frame(angle, x0, top, x1, bottom)
        if cur is not None:
            cu0, cv0, cu1, cv1 = cur["box"]
            gap = u0 - cu1
            mid, cmid = (v0 + v1) / 2, (cv0 + cv1) / 2
            same_line = abs(mid - cmid) < 0.45 * max(size, cur["size"])
            close = -0.6 * size < gap < 0.25 * size or (is_cjk(ch) and is_cjk(cur["text"][-1]) and -0.6 * size < gap < 0.6 * size)
            if angle != cur["angle"] or not same_line or not close or abs(size - cur["size"]) > 0.3 * cur["size"]:
                flush()
        if cur is None:
            weight = raw.FPDFText_GetFontWeight(tp, i)
            color = (0.0, 0.0, 0.0)
            if raw.FPDFText_GetFillColor(tp, i, R, G, B, A):
                color = (R.value / 255, G.value / 255, B.value / 255)
            cur = {"text": "", "box": (u0, v0, u1, v1), "size": size, "angle": angle, "bold": weight >= 600, "color": color}
        cu0, cv0, cu1, cv1 = cur["box"]
        # The line box uses the font size, not the tight glyph box, so lines of mixed glyphs line up.
        cur["box"] = (min(cu0, u0), min(cv0, v0), max(cu1, u1), max(cv1, v1))
        cur["text"] += ch
    flush()
    return words


def _images(page, left: float, top_edge: float, width: float, height: float) -> list[tuple[float, float, float, float]]:
    out = []
    try:
        for obj in page.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,), max_depth=4):
            x0, y0, x1, y1 = obj.get_bounds() if hasattr(obj, "get_bounds") else obj.get_pos()
            box = (max(0.0, x0 - left), max(0.0, top_edge - y1), min(width, x1 - left), min(height, top_edge - y0))
            if box[2] - box[0] > 2 and box[3] - box[1] > 2:
                out.append(box)
    except Exception:  # pragma: no cover - odd objects
        pass
    return out
