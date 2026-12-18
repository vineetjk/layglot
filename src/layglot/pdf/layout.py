"""Group words (from the PDF text layer or from OCR) into lines and blocks."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field, replace

from ..text import has_han, is_cjk, join

BULLET = re.compile(r"^([•·▪●○◦‣\-–—*]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])\s")


@dataclass
class Word:
    x0: float
    top: float
    x1: float
    bottom: float
    text: str
    size: float
    bold: bool = False
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)
    angle: int = 0  # 0, 90, 180 or 270: the direction the text reads, counter-clockwise
    conf: float = 100.0  # OCR confidence; 100 for text read from the PDF itself


@dataclass
class Block:
    x0: float
    top: float
    x1: float
    bottom: float
    text: str
    size: float
    bold: bool = False
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)
    source: str = "text"  # "text" (PDF text layer) or "ocr"
    align: str = "left"
    lines: int = 1
    cover: bool = False  # paint a background box before drawing (needed when the original text stays visible)
    bg: tuple[float, float, float] = (1.0, 1.0, 1.0)
    angle: int = 0
    vertical: bool = False  # CJK written top to bottom, one character per line
    translate: bool = True  # False: keep the original as it is (English, part numbers, ...)
    room: tuple[float, float, float, float] | None = None  # free space around the block, page coordinates

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.bottom - self.top

    def to_dict(self) -> dict:
        return {
            "bbox": [round(self.x0, 1), round(self.top, 1), round(self.x1, 1), round(self.bottom, 1)],
            "text": self.text,
            "size": round(self.size, 1),
            "source": self.source,
            "angle": self.angle,
            "vertical": self.vertical,
        }


@dataclass
class _Line:
    words: list[Word] = field(default_factory=list)

    @property
    def x0(self): return min(w.x0 for w in self.words)
    @property
    def x1(self): return max(w.x1 for w in self.words)
    @property
    def top(self): return min(w.top for w in self.words)
    @property
    def bottom(self): return max(w.bottom for w in self.words)
    @property
    def size(self): return statistics.median(w.size for w in self.words)
    @property
    def text(self):
        out = ""
        for w in self.words:
            out = join(out, w.text)
        return out


def _lines(words: list[Word]) -> list[_Line]:
    """Words on the same baseline, split where a wide gap suggests a new column or table cell."""
    rows: list[list[Word]] = []
    for w in sorted(words, key=lambda w: (w.top, w.x0)):
        mid = (w.top + w.bottom) / 2
        for row in rows:
            ref = row[0]
            ref_mid = (ref.top + ref.bottom) / 2
            if abs(mid - ref_mid) < 0.45 * max(ref.size, w.size) and abs(w.size - ref.size) < 0.5 * ref.size:
                row.append(w)
                break
        else:
            rows.append([w])

    lines: list[_Line] = []
    for row in rows:
        row.sort(key=lambda w: w.x0)
        current = _Line([row[0]])
        for w in row[1:]:
            gap = w.x0 - current.words[-1].x1
            if gap > 1.4 * max(w.size, current.words[-1].size):
                lines.append(current)
                current = _Line([w])
            else:
                current.words.append(w)
        lines.append(current)
    return sorted(lines, key=lambda l: (round(l.top), l.x0))


def _overlap(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def group_words(words: list[Word], source: str = "text", paragraphs: bool = True) -> list[Block]:
    """Words -> blocks. Text in each direction is grouped in its own frame, then mapped back.

    paragraphs=False keeps every line as its own block, which suits drawings, where
    labels stacked under each other (a designator, its name, its part number) are
    separate things and must not be reflowed into one paragraph.
    """
    from .textlayer import from_frame, to_frame

    words = [w for w in words if w.text.strip()]
    blocks: list[Block] = []
    for angle in sorted({w.angle for w in words}):
        group = [w for w in words if w.angle == angle]
        if angle:
            group = [replace(w, **dict(zip(("x0", "top", "x1", "bottom"), to_frame(angle, w.x0, w.top, w.x1, w.bottom)))) for w in group]
        for b in _group(group, source, paragraphs and angle == 0):
            if angle:
                b.x0, b.top, b.x1, b.bottom = from_frame(angle, b.x0, b.top, b.x1, b.bottom)
                b.angle = angle
            blocks.append(b)
    return stack_vertical(blocks)


def _group(words: list[Word], source: str, paragraphs: bool) -> list[Block]:
    if not words:
        return []
    groups: list[list[_Line]] = []
    for line in _lines(words):
        target = None
        starts_item = bool(BULLET.match(line.text))  # a list item starts its own block
        for g in ([] if (starts_item or not paragraphs) else reversed(groups)):
            last = g[-1]
            size = max(line.size, last.size)
            vgap = line.top - last.bottom
            if vgap < -0.3 * size or vgap > 0.9 * size:
                continue
            if abs(line.size - last.size) > 0.2 * size:
                continue
            overlap = _overlap(line.x0, line.x1, last.x0, last.x1)
            narrow = min(line.x1 - line.x0, last.x1 - last.x0)
            if overlap < 0.3 * narrow and abs(line.x0 - last.x0) > 1.5 * size:
                continue
            target = g
            break
        if target is None:
            groups.append([line])
        else:
            target.append(line)

    blocks: list[Block] = []
    for g in groups:
        all_words = [w for l in g for w in l.words]
        text = ""
        for l in g:
            t = l.text
            if not text:
                text = t
            elif text.endswith("-") and t[:1].islower():
                text = text[:-1] + t  # re-join hyphenated words
            else:
                text = join(text, t)
        bold_share = sum(1 for w in all_words if w.bold) / len(all_words)
        colors = sorted(all_words, key=lambda w: len(w.text), reverse=True)
        blocks.append(
            Block(
                x0=min(l.x0 for l in g),
                top=min(l.top for l in g),
                x1=max(l.x1 for l in g),
                bottom=max(l.bottom for l in g),
                text=re.sub(r"\s+", " ", text).strip(),
                size=statistics.median(w.size for w in all_words),
                bold=bold_share > 0.6,
                color=colors[0].color,
                source=source,
                align=_alignment(g),
                lines=len(g),
            )
        )
    return blocks


def stack_vertical(blocks: list[Block]) -> list[Block]:
    """Merge single CJK characters stacked in a column (vertical writing) into one block."""
    singles = [b for b in blocks if b.angle == 0 and len(b.text) == 1 and is_cjk(b.text)]
    if len(singles) < 2:
        return blocks
    singles.sort(key=lambda b: (b.top, b.x0))
    used: set[int] = set()
    merged: list[Block] = []
    for i, b in enumerate(singles):
        if id(b) in used:
            continue
        column = [b]
        for c in singles[i + 1 :]:
            if id(c) in used:
                continue
            last = column[-1]
            cx, lx = (c.x0 + c.x1) / 2, (last.x0 + last.x1) / 2
            gap = c.top - last.bottom
            if abs(cx - lx) < 0.35 * last.size and -0.2 * last.size < gap < 0.7 * last.size and abs(c.size - last.size) < 0.2 * last.size:
                column.append(c)
        if len(column) < 2:
            continue
        for c in column:
            used.add(id(c))
        merged.append(
            Block(
                x0=min(c.x0 for c in column), top=column[0].top, x1=max(c.x1 for c in column), bottom=column[-1].bottom,
                text="".join(c.text for c in column), size=column[0].size, bold=column[0].bold, color=column[0].color,
                source=column[0].source, vertical=True, lines=1,
            )
        )
    if not merged:
        return blocks
    return [b for b in blocks if id(b) not in used] + merged


def _alignment(lines: list[_Line]) -> str:
    if len(lines) < 2:
        return "left"
    size = statistics.median(l.size for l in lines)
    lefts = [l.x0 for l in lines]
    rights = [l.x1 for l in lines]
    centers = [(l.x0 + l.x1) / 2 for l in lines]
    spread = lambda xs: max(xs) - min(xs)
    if spread(lefts) < 0.5 * size:
        return "left"
    if spread(centers) < 0.5 * size:
        return "center"
    if spread(rights) < 0.5 * size:
        return "right"
    return "left"
