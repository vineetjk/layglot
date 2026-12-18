"""Read words and image regions from a PDF page's own text layer."""

from __future__ import annotations

from dataclasses import dataclass, field

from .layout import Word


@dataclass
class PageContent:
    width: float
    height: float
    words: list[Word] = field(default_factory=list)
    rotated_chars: int = 0
    images: list[tuple[float, float, float, float]] = field(default_factory=list)  # x0, top, x1, bottom

    @property
    def char_count(self) -> int:
        return sum(len(w.text.strip()) for w in self.words)

    def image_coverage(self) -> float:
        area = self.width * self.height
        if area <= 0:
            return 0.0
        covered = sum((x1 - x0) * (b - t) for x0, t, x1, b in self.images)
        return min(1.0, covered / area)


def _rgb(color) -> tuple[float, float, float]:
    if color is None:
        return (0.0, 0.0, 0.0)
    if isinstance(color, (int, float)):
        color = (color,)
    color = tuple(float(c) for c in color if isinstance(c, (int, float)))
    if len(color) == 1:
        return (color[0],) * 3
    if len(color) == 3:
        return color  # type: ignore[return-value]
    if len(color) == 4:
        c, m, y, k = color
        return ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    return (0.0, 0.0, 0.0)


def read_page(page) -> PageContent:
    """page is a pdfplumber Page."""
    content = PageContent(width=float(page.width), height=float(page.height))
    words = page.extract_words(
        x_tolerance=1.5,
        y_tolerance=2,
        keep_blank_chars=False,
        use_text_flow=False,
        extra_attrs=["size", "fontname", "non_stroking_color", "upright"],
    )
    for w in words:
        if not w.get("upright", True):
            content.rotated_chars += len(w["text"])
            continue
        font = (w.get("fontname") or "").lower()
        content.words.append(
            Word(
                x0=float(w["x0"]),
                top=float(w["top"]),
                x1=float(w["x1"]),
                bottom=float(w["bottom"]),
                text=w["text"],
                size=float(w.get("size") or (w["bottom"] - w["top"])),
                bold=any(k in font for k in ("bold", "black", "heavy", "semibold")),
                color=_rgb(w.get("non_stroking_color")),
            )
        )
    for img in page.images:
        x0 = max(0.0, float(img["x0"]))
        top = max(0.0, float(img["top"]))
        x1 = min(content.width, float(img["x1"]))
        bottom = min(content.height, float(img["bottom"]))
        if x1 - x0 > 2 and bottom - top > 2:
            content.images.append((x0, top, x1, bottom))
    return content
