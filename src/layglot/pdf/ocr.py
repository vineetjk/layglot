"""OCR for scanned pages and for text inside pictures, using Tesseract."""

from __future__ import annotations

import functools
import logging
import shutil

from PIL import Image, ImageOps

from .layout import Word

log = logging.getLogger(__name__)

# Tesseract script (from orientation and script detection) -> language packs to try, best first.
SCRIPT_LANGS = {
    "Latin": ["eng", "deu", "fra", "spa", "ita", "por", "nld", "pol", "tur", "vie", "ces", "swe"],
    "Cyrillic": ["rus", "ukr", "bul", "srp"],
    "Han": ["chi_sim", "chi_tra"],
    "Japanese": ["jpn"],
    "Hangul": ["kor"],
    "Korean": ["kor"],
    "Arabic": ["ara", "fas", "urd"],
    "Devanagari": ["hin", "mar", "nep"],
    "Greek": ["ell"],
    "Hebrew": ["heb"],
    "Thai": ["tha"],
    "Bengali": ["ben"],
    "Tamil": ["tam"],
    "Telugu": ["tel"],
    "Kannada": ["kan"],
    "Malayalam": ["mal"],
    "Gujarati": ["guj"],
    "Gurmukhi": ["pan"],
}
MAX_LANGS = 4


def available() -> bool:
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return shutil.which("tesseract") is not None


@functools.lru_cache(maxsize=1)
def installed_languages() -> tuple[str, ...]:
    import pytesseract

    try:
        return tuple(l for l in pytesseract.get_languages(config="") if l not in ("osd", "equ"))
    except Exception:  # pragma: no cover - depends on the system
        return ("eng",)


def detect_script(image: Image.Image) -> str | None:
    import pytesseract

    try:
        osd = pytesseract.image_to_osd(image, output_type=pytesseract.Output.DICT)
        return osd.get("script")
    except Exception:
        return None  # too little text to decide


def choose_langs(image: Image.Image, setting: str, hint: str | None = None) -> str:
    installed = installed_languages()
    if setting and setting != "auto":
        return setting
    script = hint or detect_script(image)
    wanted = SCRIPT_LANGS.get(script or "", [])
    langs = [l for l in wanted if l in installed][:MAX_LANGS]
    if not langs:
        langs = [l for l in SCRIPT_LANGS["Latin"] if l in installed][:MAX_LANGS] or list(installed[:1]) or ["eng"]
    return "+".join(langs)


def ocr_words(
    image: Image.Image,
    scale: float,
    offset: tuple[float, float] = (0.0, 0.0),
    langs: str = "eng",
    min_conf: int = 55,
    sparse: bool = False,
) -> list[Word]:
    """OCR an image. scale converts image pixels to PDF points; offset is where the image sits on the page."""
    import pytesseract

    config = "--psm 11" if sparse else "--psm 3"
    # Grayscale with stretched contrast reads coloured text (red on blue, white on dark) far better.
    prepared = ImageOps.autocontrast(ImageOps.grayscale(image))
    data = pytesseract.image_to_data(prepared, lang=langs, config=config, output_type=pytesseract.Output.DICT)
    words: list[Word] = []
    ox, oy = offset
    for i, text in enumerate(data["text"]):
        text = (text or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if not text or conf < min_conf:
            continue
        if not any(ch.isalnum() for ch in text) and len(text) > 2:
            continue  # runs of symbols are usually picture edges read as text
        left, top, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        words.append(
            Word(
                x0=ox + left * scale,
                top=oy + top * scale,
                x1=ox + (left + w) * scale,
                bottom=oy + (top + h) * scale,
                text=text,
                size=max(4.0, h * scale * 1.05),
            )
        )
    return words


def sample_colors(image: Image.Image, box_px: tuple[int, int, int, int]) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return (background, text) colours for a box in a rendered page, as 0-1 RGB."""
    img = image.convert("RGB")
    W, H = img.size
    x0, y0, x1, y1 = box_px
    pad = 3
    ring = []
    for (a, b, c, d) in (
        (x0 - pad, y0 - pad, x1 + pad, y0),
        (x0 - pad, y1, x1 + pad, y1 + pad),
        (x0 - pad, y0, x0, y1),
        (x1, y0, x1 + pad, y1),
    ):
        a, b, c, d = max(0, a), max(0, b), min(W, c), min(H, d)
        if c > a and d > b:
            ring.extend(_pixels(img.crop((a, b, c, d))))
    bg = _median(ring) if ring else (255, 255, 255)
    inside = list(_pixels(img.crop((max(0, x0), max(0, y0), min(W, x1), min(H, y1))))) if x1 > x0 and y1 > y0 else []
    far = [p for p in inside if sum(abs(p[i] - bg[i]) for i in range(3)) > 120]
    if far:
        fg = _median(far)
    else:
        fg = (0, 0, 0) if sum(bg) > 380 else (255, 255, 255)
    return tuple(c / 255 for c in bg), tuple(c / 255 for c in fg)  # type: ignore[return-value]


def _pixels(img: Image.Image):
    getter = getattr(img, "get_flattened_data", None) or img.getdata  # Pillow 14 renames getdata
    return getter()


def _median(pixels) -> tuple[int, int, int]:
    pixels = list(pixels)
    if len(pixels) > 4000:
        pixels = pixels[:: len(pixels) // 4000]
    return tuple(sorted(p[i] for p in pixels)[len(pixels) // 2] for i in range(3))  # type: ignore[return-value]
