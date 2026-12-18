"""OCR for scanned pages and for text inside pictures, using Tesseract."""

from __future__ import annotations

import functools
import logging
import re
import shutil

from ..text import han_count, has_han
from PIL import Image, ImageOps

from .layout import Word

log = logging.getLogger(__name__)

# Tesseract script (from orientation and script detection) -> language packs to try, best first.
SCRIPT_LANGS = {
    "Latin": ["eng", "deu", "fra", "spa", "ita", "por", "nld", "pol", "tur", "vie", "ces", "swe"],
    "Cyrillic": ["rus", "ukr", "bul", "srp"],
    "Han": ["chi_sim", "eng"],  # Chinese drawings nearly always carry English and codes too
    "HanTraditional": ["chi_tra", "eng"],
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
        script = pytesseract.image_to_osd(image, output_type=pytesseract.Output.DICT).get("script")
    except Exception:
        script = None  # too little text to decide
    installed = installed_languages()
    unreadable = not any(l in installed for l in SCRIPT_LANGS.get(script or "", []))
    if (script in (None, "Latin", "Japanese") or unreadable) and "chi_sim" in installed and _has_chinese(image):
        # A drawing is mostly English codes and numbers, so script detection says Latin (or
        # Japanese, for sparse Chinese labels) even when every label is Chinese. A quick
        # Chinese read settles it.
        return "Han"
    return script


def _has_chinese(image: Image.Image, enough: int = 6) -> bool:
    import pytesseract

    small = image if image.width <= 2000 else image.resize((image.width // 2, image.height // 2), Image.LANCZOS)
    prepared = ImageOps.autocontrast(ImageOps.grayscale(small))
    try:
        data = pytesseract.image_to_data(prepared, lang="chi_sim", config="--psm 11", output_type=pytesseract.Output.DICT)
    except Exception:
        return False
    found = 0
    for text, conf in zip(data["text"], data["conf"]):
        try:
            conf = float(conf)
        except (TypeError, ValueError):
            continue
        if conf >= 75 and han_count(text or "") >= 2:
            found += 1
    return found >= enough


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
    weak_conf: int | None = None,
) -> list[Word]:
    """OCR an image. scale converts image pixels to PDF points; offset is where the image sits on the page.

    weak_conf lets through Chinese words down to that confidence; the caller keeps them
    only next to confident ones (a faint character in the middle of a label).
    """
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
        # With weak_conf, doubtful words are kept (marked by their low conf) for the caller:
        # Chinese ones may be confirmed by their neighbours, Latin ones read again as Chinese.
        floor = min_conf if weak_conf is None else min(weak_conf, min_conf)
        if not text or conf < floor:
            continue
        if not any(ch.isalnum() for ch in text) and len(text) > 2:
            continue  # runs of symbols are usually picture edges read as text
        left, top, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        if has_han(text):
            text, left, w = _trim_han(text, left, w, h)
            if not text:
                continue
        words.append(
            Word(
                x0=ox + left * scale,
                top=oy + top * scale,
                x1=ox + (left + w) * scale,
                bottom=oy + (top + h) * scale,
                text=text,
                # Chinese characters are square, but Tesseract's box follows the ink (一 is
                # flat, 小 is narrow, a box can include the gap to the next character).
                size=max(4.0, (min(h, w / max(1, len(text))) if has_han(text) else h) * scale * 1.05),
                conf=conf,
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
    far = sorted(
        (p for p in inside if sum(abs(p[i] - bg[i]) for i in range(3)) > 120),
        key=lambda p: -sum(abs(p[i] - bg[i]) for i in range(3)),
    )
    if far:
        # Anti-aliased edges are half background; the strongest third is the ink itself.
        fg = _median(far[: max(1, len(far) // 3)])
    else:
        fg = (0, 0, 0) if sum(bg) > 380 else (255, 255, 255)
    if sum(bg) > 3 * 180 and max(fg) - min(fg) < 40 and sum(fg) < 3 * 170:
        # Grey ink on a light page is black text softened by the scan; draw it black.
        fg = (25, 25, 25)
    return tuple(c / 255 for c in bg), tuple(c / 255 for c in fg)  # type: ignore[return-value]


def _pixels(img: Image.Image):
    getter = getattr(img, "get_flattened_data", None) or img.getdata  # Pillow 14 renames getdata
    return getter()


def _median(pixels) -> tuple[int, int, int]:
    pixels = list(pixels)
    if len(pixels) > 4000:
        pixels = pixels[:: len(pixels) // 4000]
    return tuple(sorted(p[i] for p in pixels)[len(pixels) // 2] for i in range(3))  # type: ignore[return-value]


def _thickness(d):
    """For each dark pixel, the length of the dark run through it, down the columns."""
    import numpy as np

    h = d.shape[0]
    up = np.zeros(d.shape, dtype=np.int32)
    down = np.zeros(d.shape, dtype=np.int32)
    run = np.zeros(d.shape[1], dtype=np.int32)
    for i in range(h):
        run = (run + 1) * d[i]
        up[i] = run
    run = np.zeros(d.shape[1], dtype=np.int32)
    for i in range(h - 1, -1, -1):
        run = (run + 1) * d[i]
        down[i] = run
    return up + down - 1


def _runs(d, L: int):
    """Mask of pixels that lie in a horizontal dark run at least L long."""
    import numpy as np

    if d.shape[1] < L:
        return np.zeros(d.shape, dtype=bool)
    cs = np.zeros((d.shape[0], d.shape[1] + 1), dtype=np.int32)
    np.cumsum(d, axis=1, out=cs[:, 1:])
    full = (cs[:, L:] - cs[:, :-L]) == L  # window starting at j is all dark
    fc = np.zeros((d.shape[0], full.shape[1] + 1), dtype=np.int32)
    np.cumsum(full, axis=1, out=fc[:, 1:])
    # pixel j is covered if a full window starts in [j-L+1, j]
    j = np.arange(d.shape[1])
    hi = np.minimum(j + 1, full.shape[1])
    lo = np.clip(j - L + 1, 0, full.shape[1])
    return (fc[:, hi] - fc[:, lo]) > 0


def remove_lines(image: Image.Image, min_len_px: int = 60, thick_px: int = 6) -> Image.Image:
    """White out horizontal and vertical lines (wires, frames, table borders).

    Tesseract reads labels in a drawing much better when the lines running past
    and under them are gone. A run longer than four times min_len_px is always a
    line; a shorter one goes only if it is thin, because the strokes of large or
    bold lettering are long too, but thick.
    """
    import numpy as np

    gray = np.asarray(ImageOps.grayscale(image))
    dark = gray < 160
    out = gray.copy()
    for axis in (0, 1):
        d = dark if axis == 1 else dark.T
        covered = _runs(d, 4 * min_len_px) | (_runs(d, min_len_px) & (_thickness(d) <= thick_px))
        if axis == 1:
            out[covered] = 255
        else:
            out.T[covered] = 255
    return Image.fromarray(out)


# Characters Tesseract reports when it reads a line, dash or tick in a drawing as Chinese.
LINE_LIKE = set("一二三丨—–-_=~.,:;'\"`|/\\()（）《》〈〉“”‘’，。：；、·")
EDGE_PUNCT = "“”‘’\"'`《》〈〉,，.。:：;；、·|"


def _trim_han(text: str, left: int, width: int, height: int) -> tuple[str, int, int]:
    """Drop stray punctuation at the ends of a Chinese word, and words that are only line noise."""
    if all(ch in LINE_LIKE for ch in text):
        # A real 一/二/三 is about as tall as it is wide; a dash read as one is flat.
        if not has_han(text.strip(EDGE_PUNCT)) or height < 0.6 * width / max(1, len(text)):
            return "", left, width
    n = len(text)
    lead = len(text) - len(text.lstrip(EDGE_PUNCT))
    trail = len(text) - len(text.rstrip(EDGE_PUNCT))
    if lead or trail:
        step = width / max(1, n)
        text = text[lead : n - trail]
        left = int(left + lead * step)
        width = int(width - (lead + trail) * step)
    return text, left, width


def retry_as_chinese(image: Image.Image, words: list[Word], scale: float, offset=(0.0, 0.0), langs: str = "chi_sim", limit: int = 120) -> list[Word]:
    """Read again, as Chinese, the words that the mixed pass read as doubtful Latin.

    Small Chinese labels next to part numbers are often read as Latin junk ("Wis" for
    断路器) when Tesseract reads Chinese and English together. Each doubtful word is cut
    out, enlarged and read alone with the Chinese model; a confident Chinese reading
    replaces it.
    """
    import pytesseract

    ox, oy = offset
    out: list[Word] = []
    tried = 0
    for w in words:
        if has_han(w.text) or w.conf >= 75 or tried >= limit:
            out.append(w)
            continue
        h = w.bottom - w.top
        letters = sum(ch.isalpha() for ch in w.text)
        if letters < 2 or any(ch.isdigit() for ch in w.text) or not (2.5 <= h <= 14) or (w.x1 - w.x0) > 10 * h:
            out.append(w)
            continue
        tried += 1
        pad = 0.3 * h
        box = (
            int((w.x0 - ox - pad) / scale),
            int((w.top - oy - pad) / scale),
            int((w.x1 - ox + pad) / scale),
            int((w.bottom - oy + pad) / scale),
        )
        crop = ImageOps.autocontrast(ImageOps.grayscale(image.crop(box)))
        crop = crop.resize((max(1, crop.width * 3), max(1, crop.height * 3)), Image.LANCZOS)
        data = pytesseract.image_to_data(crop, lang=langs, config="--psm 7", output_type=pytesseract.Output.DICT)
        parts = [(t.strip(), float(c)) for t, c in zip(data["text"], data["conf"]) if (t or "").strip()]
        text = "".join(t for t, _ in parts).strip(EDGE_PUNCT)
        confs = [c for _, c in parts]
        if text and has_han(text) and confs and min(confs) >= 50 and sum(confs) / len(confs) >= 70:
            out.append(Word(w.x0, w.top, w.x1, w.bottom, text, w.size, conf=min(confs)))
        else:
            out.append(w)
    return out


def read_rows(image: Image.Image, words: list[Word], scale: float, langs: str, min_han: int = 8) -> list[Word]:
    """Read sentence rows (drawing notes) again as one line.

    Sparse OCR breaks a note like "1. 所有接地线采用黄绿双色线，截面积不小于2.5mm²。" into
    pieces and drops characters between them. Reading the row's strip on its own, as a
    single line, gets the whole sentence; it replaces the pieces when it reads at least as
    much Chinese with good confidence.
    """
    import pytesseract

    from ..text import join

    def same_row(a: Word, b: Word) -> bool:
        overlap = min(a.bottom, b.bottom) - max(a.top, b.top)
        return overlap >= 0.5 * max(1e-6, min(a.bottom - a.top, b.bottom - b.top))

    rows: list[list[Word]] = []
    def middle(w: Word) -> float:
        return (w.top + w.bottom) / 2

    for w in sorted(words, key=lambda w: w.x0):
        fits = [
            row
            for row in rows
            if same_row(row[-1], w) and -0.5 * row[-1].size <= w.x0 - row[-1].x1 <= 3 * max(row[-1].size, w.size)
        ]
        if fits:
            # A piece with a tall box overlaps two lines; it belongs to the one its middle is on.
            min(fits, key=lambda row: abs(middle(row[-1]) - middle(w))).append(w)
        else:
            rows.append([w])
    out: list[Word] = []
    read: list[Word] = []
    for row in rows:
        han = sum(han_count(w.text) for w in row)
        # Only sentences: labels side by side (变压器 T1 10kVA, 接线盒 JB1) keep their codes
        # exactly as the picture has them, which a re-read could change.
        if len(row) < 2 or han < min_han:
            out += row
            continue
        size = sorted(w.size for w in row if has_han(w.text))[len([w for w in row if has_han(w.text)]) // 2]
        x0, x1 = min(w.x0 for w in row), max(w.x1 for w in row)
        # Some pieces come back with boxes far taller than the line; the middle ones are right.
        tops = sorted(w.top for w in row)
        bottoms = sorted(w.bottom for w in row)
        top, bottom = tops[len(tops) // 2], bottoms[len(bottoms) // 2]
        pad = 0.3 * size
        box = (int((x0 - pad) / scale), int((top - pad) / scale), int((x1 + pad) / scale), int((bottom + pad) / scale))
        crop = ImageOps.autocontrast(ImageOps.grayscale(image.crop(box)))
        crop = crop.resize((max(1, crop.width * 2), max(1, crop.height * 2)), Image.LANCZOS)
        text, mean = "", 0.0
        for lang in dict.fromkeys((langs, "chi_tra" if "chi_tra" in langs else "chi_sim")):
            text, mean = _read_line(crop, lang, join)
            if mean >= 60 and han_count(text) >= han:
                break
        if mean >= 60 and han_count(text) >= han:
            # "2.5mm²" is nearly always read as "2.5mm2" (often with a stray letter).
            text = re.sub(r"(\d)\s?mm2[a-z]?(?![\w])", "\\1mm²", text)
            out.append(Word(x0, top, x1, bottom, text, size, conf=mean))
            read.append(out[-1])
        else:
            log.debug("row re-read rejected (%.0f): %s", mean, text)
            out += row

    def inside(w: Word, r: Word) -> bool:
        ix = min(w.x1, r.x1) - max(w.x0, r.x0)
        slack = 0.3 * r.size
        return ix >= 0.6 * max(1e-6, w.x1 - w.x0) and r.top - slack <= middle(w) <= r.bottom + slack

    # Pieces of a re-read row that the grouping put in another row are now read twice.
    return [w for w in out if any(w is r for r in read) or not any(inside(w, r) for r in read)]


def _read_line(crop: Image.Image, lang: str, join) -> tuple[str, float]:
    import pytesseract

    try:
        data = pytesseract.image_to_data(crop, lang=lang, config="--psm 7", output_type=pytesseract.Output.DICT)
    except Exception:
        return "", 0.0
    text, confs = "", []
    for t, c in zip(data["text"], data["conf"]):
        t = (t or "").strip()
        try:
            c = float(c)
        except (TypeError, ValueError):
            continue
        if t and c >= 0:
            text = join(text, t) if text else t
            if has_han(t):
                confs.append(c)
    return text, (sum(confs) / len(confs) if confs else 0.0)
