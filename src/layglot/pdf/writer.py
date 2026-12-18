"""Draw translated blocks onto a transparent overlay page with ReportLab."""

from __future__ import annotations

import io
import logging
import os
from pathlib import Path

from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .layout import Block

log = logging.getLogger(__name__)

FONT_DIRS = [
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "/usr/share/fonts/TTF",
    "/Library/Fonts",
    "C:/Windows/Fonts",
]
_fonts: tuple[str, str] | None = None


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


def fit_text(text: str, font: str, size: float, width: float, height: float, min_ratio: float = 0.45) -> tuple[float, list[str]]:
    """Largest font size (down to min_ratio of the original) at which the text fits the box."""
    width = max(width, 4.0)
    floor = max(3.5, size * min_ratio)
    current = size
    while True:
        lines = simpleSplit(text, font, current, width) or [""]
        if len(lines) * current * 1.15 <= height * 1.12 + 0.5 or current <= floor:
            return current, lines
        current = max(floor, current - max(0.25, current * 0.04))


def render_overlay(width: float, height: float, blocks: list[Block], texts: list[str]) -> bytes:
    regular, bold = fonts()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))
    for block, text in zip(blocks, texts):
        if not text.strip():
            continue
        if block.cover:
            c.setFillColorRGB(*block.bg)
            c.rect(block.x0 - 1, height - block.bottom - 1, block.width + 2, block.height + 2, stroke=0, fill=1)
        font = bold if block.bold else regular
        # A one-line label may grow a little to the right instead of shrinking too far.
        box_w = block.width * (1.15 if block.lines == 1 else 1.0)
        size, lines = fit_text(text, font, block.size, box_w, block.height)
        c.setFillColorRGB(*block.color)
        c.setFont(font, size)
        leading = size * 1.15
        y = height - block.top - size * 0.88
        for line in lines:
            if block.align == "center":
                c.drawCentredString((block.x0 + block.x1) / 2, y, line)
            elif block.align == "right":
                c.drawRightString(block.x1, y, line)
            else:
                c.drawString(block.x0, y, line)
            y -= leading
    c.showPage()
    c.save()
    return buf.getvalue()
