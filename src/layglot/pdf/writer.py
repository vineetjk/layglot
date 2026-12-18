"""Fit translated text into the drawing and draw it on an overlay.

Labels in a drawing rarely have room for an English text that is longer than the
Chinese one. Each label first looks for free space next to it: up to the nearest
other text, the nearest line of the drawing that crosses its path (a cell wall,
a wire, a frame) or the page edge. Within that space the text is set on one line
if it fits, wrapped onto more lines if there is room below, condensed a little,
and only then made smaller. What still does not fit is reported, so the pipeline
can ask for a shorter wording and fit again.

Text at 90, 180 and 270 degrees is fitted in its own frame and drawn rotated.
Chinese written in a column, one character under the other, is drawn rotated by
90 degrees along that column.
"""

from __future__ import annotations

import io
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .layout import Block
from .textlayer import to_frame

log = logging.getLogger(__name__)

FONT_DIRS = [
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "/usr/share/fonts/TTF",
    "/Library/Fonts",
    "C:/Windows/Fonts",
]
_fonts: tuple[str, str] | None = None

LEADING = 1.16
MIN_SCALE = 0.82  # horizontal condensing allowed before the size goes down


def fonts() -> tuple[str, str]:
    """Regular and bold font names. DejaVu Sans covers Latin, Greek and Cyrillic; falls back to Helvetica."""
    global _fonts
    if _fonts:
        return _fonts
    custom = os.environ.get("LAYGLOT_FONT")
    custom_bold = os.environ.get("LAYGLOT_FONT_BOLD")
    candidates = []
    if custom:
        candidates.append((Path(custom), Path(custom_bold or custom)))
    for d in FONT_DIRS:
        candidates.append((Path(d) / "DejaVuSans.ttf", Path(d) / "DejaVuSans-Bold.ttf"))
    for regular, bold in candidates:
        if regular.exists():
            try:
                pdfmetrics.registerFont(TTFont("Layglot-Regular", str(regular)))
                pdfmetrics.registerFont(TTFont("Layglot-Bold", str(bold if bold.exists() else regular)))
                _fonts = ("Layglot-Regular", "Layglot-Bold")
                return _fonts
            except Exception as exc:  # pragma: no cover
                log.warning("Could not load font %s: %s", regular, exc)
    _fonts = ("Helvetica", "Helvetica-Bold")
    return _fonts


@dataclass
class Fit:
    block: Block
    text: str
    lines: list[str]
    size: float
    scale: float  # horizontal scale, 1.0 = normal
    angle: int
    frame: tuple[float, float, float, float]  # original box in the text's frame
    left: float  # where the lines may start and end, in the frame
    right: float
    overflow: float = 1.0  # > 1: how much too long the text still is
    budget: int = 0  # characters that would fit at the smallest allowed size
    font: str = ""

    @property
    def fits(self) -> bool:
        return self.overflow <= 1.0


@dataclass
class Room:
    left: float
    top: float
    right: float
    bottom: float


@dataclass
class PageGeometry:
    """Obstacles on one page, in top-left page coordinates."""

    width: float
    height: float
    boxes: np.ndarray  # (n, 4) x0, top, x1, bottom of every text block on the page
    segs: np.ndarray  # (m, 4) x0, top, x1, bottom of every straight line of the drawing
    _frames: dict = field(default_factory=dict)

    @classmethod
    def build(cls, width, height, blocks: list[Block], segments_tl: list[tuple[float, float, float, float]]):
        boxes = np.array([(b.x0, b.top, b.x1, b.bottom) for b in blocks], dtype=float).reshape(-1, 4)
        segs = np.array(segments_tl, dtype=float).reshape(-1, 4)
        return cls(width, height, boxes, segs)

    def in_frame(self, angle: int):
        if angle not in self._frames:
            page = np.array([[0, 0, self.width, self.height]], dtype=float)
            self._frames[angle] = (_frame_boxes(angle, self.boxes), _frame_boxes(angle, self.segs), _frame_boxes(angle, page)[0])
        return self._frames[angle]


def _frame_boxes(angle: int, a: np.ndarray) -> np.ndarray:
    x0, t, x1, b = a[:, 0], a[:, 1], a[:, 2], a[:, 3]
    if angle == 90:
        return np.stack([-b, x0, -t, x1], axis=1)
    if angle == 270:
        return np.stack([t, -x1, b, -x0], axis=1)
    if angle == 180:
        return np.stack([-x1, -b, -x0, -t], axis=1)
    return a.copy()


def draw_angle(block: Block) -> int:
    return 90 if block.vertical else block.angle


def find_room(geo: PageGeometry, block: Block, index: int | None) -> Room:
    """Free space around a block, in its drawing frame."""
    angle = draw_angle(block)
    boxes, segs, page = geo.in_frame(angle)
    u0, v0, u1, v1 = to_frame(angle, block.x0, block.top, block.x1, block.bottom)
    size = block.size
    h = v1 - v0
    pad = 0.25 * size
    band0, band1 = v0 + 0.2 * h, v1 - 0.2 * h

    others = boxes
    if index is not None and len(boxes):
        others = np.delete(boxes, index, axis=0)

    right = min(page[2] - 1.0, u1 + max(3.0 * (u1 - u0), 12.0 * size))
    left = max(page[0] + 1.0, u0 - max(3.0 * (u1 - u0), 12.0 * size))
    for a in (others, segs):
        if not len(a):
            continue
        m = (a[:, 1] < band1) & (a[:, 3] > band0)  # on the label's own line
        r = a[m & (a[:, 0] >= u1 - 0.3 * size)]
        if len(r):
            right = min(right, float(r[:, 0].min()) - pad)
        l = a[m & (a[:, 2] <= u0 + 0.3 * size)]
        if len(l):
            left = max(left, float(l[:, 2].max()) + pad)
    right = max(right, u1)
    left = min(left, u0)

    # Room below for more lines, within the width the label already has.
    bottom = min(page[3] - 1.0, v1 + 3.2 * size)
    for a in (others, segs):
        if not len(a):
            continue
        m = (a[:, 0] < u1 - 0.1 * size) & (a[:, 2] > u0 + 0.1 * size) & (a[:, 1] >= v1 - 0.25 * h)
        if m.any():
            bottom = min(bottom, float(a[m][:, 1].min()) - 0.1 * size)
    bottom = max(bottom, v1)
    if block.room is not None:
        # The label lives inside a picture (a nameplate, a sign): stay inside it.
        a0, b0, a1, b1 = to_frame(angle, *block.room)
        left, right = min(u0, max(left, a0)), max(u1, min(right, a1))
        bottom = max(v1, min(bottom, b1))
    return Room(left, v0, right, bottom)


def _width(text: str, font: str, size: float) -> float:
    return pdfmetrics.stringWidth(text, font, size)


def _wrap(text: str, font: str, size: float, scale: float, width: float) -> list[str] | None:
    lines: list[str] = []
    cur = ""
    for w in text.split():
        trial = f"{cur} {w}" if cur else w
        if _width(trial, font, size) * scale <= width:
            cur = trial
            continue
        if not cur:
            return None  # one word is longer than the line
        lines.append(cur)
        cur = w
        if _width(cur, font, size) * scale > width:
            return None
    if cur:
        lines.append(cur)
    return lines


def fit(block: Block, text: str, room: Room, min_ratio: float = 0.7) -> Fit:
    regular, bold = fonts()
    font = bold if block.bold else regular
    angle = draw_angle(block)
    u0, v0, u1, v1 = to_frame(angle, block.x0, block.top, block.x1, block.bottom)
    size0 = max(block.size, 1.0)
    align = "center" if block.vertical else block.align
    if align == "center":
        half = min((u0 + u1) / 2 - room.left, room.right - (u0 + u1) / 2)
        left, right = (u0 + u1) / 2 - half, (u0 + u1) / 2 + half
    elif align == "right":
        left, right = room.left, u1
    else:
        left, right = u0, room.right
    width = max(right - left, 1.0)
    height = max(room.bottom - v0, v1 - v0)
    text = " ".join(text.split())
    floor = max(1.6, size0 * min_ratio)
    plain = _width(text, font, 1.0)
    frame = (u0, v0, u1, v1)

    # A label on one line reads better a little smaller than broken over two.
    size = size0
    single_floor = max(floor, size0 * 0.8)
    while True:
        for scale in (1.0, 0.92, MIN_SCALE):
            if plain * size * scale <= width:
                return Fit(block, text, [text], size, scale, angle, frame, left, right, font=font)
        if size <= single_floor:
            break
        size = max(single_floor, size * 0.94)

    size = size0
    while True:
        for scale in (1.0, 0.92, MIN_SCALE):
            if plain * size * scale <= width:
                return Fit(block, text, [text], size, scale, angle, frame, left, right, font=font)
            if size * LEADING * 2 <= height + 0.15 * size:
                lines = _wrap(text, font, size, scale, width)
                if lines and len(lines) * size * LEADING <= height + 0.15 * size:
                    return Fit(block, text, lines, size, scale, angle, frame, left, right, font=font)
        if size <= floor:
            break
        size = max(floor, size * 0.92)

    # Still too long: set it on the lines there is room for at the floor size, and say by how much.
    scale = MIN_SCALE
    rows = max(1, int((height + 0.15 * size) // (size * LEADING)))
    capacity = width * rows
    need = plain * size * scale
    budget = max(1, int(len(text) * capacity / need * 0.95)) if need else len(text)
    lines = _wrap(text, font, size, scale, width) or [text]
    if len(lines) > rows:
        lines = [" ".join(lines[: len(lines) - rows + 1])] + lines[len(lines) - rows + 1 :]
    return Fit(block, text, lines, size, scale, angle, frame, left, right,
               overflow=need / capacity if capacity else 9.9, budget=budget, font=font)


def squeeze(f: Fit) -> Fit:
    """Last resort for text that still overflows: make it small enough to fit its line(s)."""
    if f.fits:
        return f
    width = f.right - f.left
    longest = max(_width(l, f.font, 1.0) for l in f.lines) * f.scale
    f.size = max(1.2, min(f.size, width / longest if longest else f.size))
    f.overflow = 1.0
    return f


def draw(c: canvas.Canvas, height: float, fits: list[Fit]) -> None:
    for f in fits:
        b = f.block
        u0, v0, u1, v1 = f.frame
        c.saveState()
        c.translate(0, height)
        if f.angle:
            c.rotate(f.angle)
        if b.cover:
            c.setFillColorRGB(*b.bg)
            # OCR boxes are already clipped against the English beside them; keep their margin small.
            m = 0.4 if b.source == "ocr" else 1.0
            c.rect(u0 - m, -(v1 + m), u1 - u0 + 2 * m, v1 - v0 + 2 * m, stroke=0, fill=1)
        c.setFillColorRGB(*b.color)
        leading = f.size * LEADING
        if len(f.lines) == 1 and f.size * 1.05 >= v1 - v0:
            first = (v0 + v1) / 2 + 0.36 * f.size  # centre one line on the original line
        else:
            first = v0 + 0.8 * f.size
        align = "center" if b.vertical else b.align
        for i, line in enumerate(f.lines):
            w = _width(line, f.font, f.size) * f.scale
            if align == "center":
                x = (f.left + f.right) / 2 - w / 2
            elif align == "right":
                x = f.right - w
            else:
                x = f.left
            t = c.beginText()
            t.setFont(f.font, f.size)
            t.setHorizScale(f.scale * 100)
            t.setTextOrigin(x, -(first + i * leading))
            t.textOut(line)
            c.drawText(t)
        c.restoreState()


def render_overlay_pages(pages: list[tuple[float, float, list[Fit]]]) -> bytes:
    """One overlay PDF with a page per (width, height, fits); fonts are embedded once."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(pages[0][0], pages[0][1]) if pages else (595, 842))
    for width, height, fits in pages:
        c.setPageSize((width, height))
        draw(c, height, fits)
        c.showPage()
    c.save()
    return buf.getvalue()
