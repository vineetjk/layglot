"""Group words (from the PDF text layer or from OCR) into lines and blocks."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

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
    def text(self): return " ".join(w.text for w in self.words)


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


def group_words(words: list[Word], source: str = "text") -> list[Block]:
    words = [w for w in words if w.text.strip()]
    if not words:
        return []
    groups: list[list[_Line]] = []
    for line in _lines(words):
        target = None
        starts_item = bool(BULLET.match(line.text))  # a list item starts its own block
        for g in ([] if starts_item else reversed(groups)):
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
                text += " " + t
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
