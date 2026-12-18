"""Translate a PDF in place, a few pages at a time, reporting progress as events.

For each page:
1. Read every character with PDFium and group them into labels and lines.
2. Pick what to translate. On a page that has Chinese (or any other non-Latin
   script) only those labels are translated; English, part numbers, designators,
   nets and units stay exactly as they are in the file.
3. Find the text operators that draw the labels being translated and take only
   those out of the content stream (pages and the Form XObjects they use).
4. Translate: codes are masked, labels made only of glossary terms are
   translated from the glossary, the rest go to the model in batches, several
   requests at a time, with a cache on disk.
5. Fit each translation into its label's free space and draw it on an overlay
   that is added to the page as one Form XObject.
Scanned pages, pictures and drawings whose text is outlined (no text layer) are
read with OCR; there the original stays and is covered before the English is drawn.
"""

from __future__ import annotations

import io
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter

from . import segments as seg
from .config import Settings
from .pdf import ocr, pageedit, writer as pw
from .pdf.layout import Block, group_words
from .pdf.textlayer import PageText, read_page
from .text import han_count, has_han, join, non_latin
from .translators import TranslationError, Translator, needs_translation

log = logging.getLogger(__name__)
EventFn = Callable[[dict], None]


class Cancelled(Exception):
    pass


@dataclass
class PagePlan:
    index: int
    text: PageText
    blocks: list[Block] = field(default_factory=list)  # every block on the page (obstacles for fitting)
    todo: list[int] = field(default_factory=list)  # blocks to draw: translated, or redrawn as they were
    redraw: set[int] = field(default_factory=set)  # blocks redrawn unchanged (an operator they share was removed)
    remove: set[tuple[int, int]] = field(default_factory=set)  # (id(node), op index)
    ops_of: dict[int, list[tuple[int, int]]] = field(default_factory=dict)  # block -> operators that draw it
    shared: dict[tuple[int, int], set[int]] = field(default_factory=dict)  # operator -> kept blocks it also draws
    root: object = None
    segments: list[tuple[float, float, float, float]] = field(default_factory=list)
    drawing: bool = False
    scanned: bool = False
    ocr_blocks: int = 0
    notes: list[str] = field(default_factory=list)
    masked: dict[int, seg.Masked] = field(default_factory=dict)
    source: dict[int, str] = field(default_factory=dict)  # block -> text sent to the model
    result: dict[int, str] = field(default_factory=dict)  # block -> final text
    fits: list = field(default_factory=list)
    geometry: object = None
    seconds: float = 0.0


def parse_pages(spec: str | None, total: int) -> list[int]:
    """'1-3,5' -> [0, 1, 2, 4]."""
    if not spec:
        return list(range(total))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a or 1), int(b or total)
            pages.update(range(start - 1, min(end, total)))
        else:
            pages.add(int(part) - 1)
    return sorted(p for p in pages if 0 <= p < total)


def render_page(doc: pdfium.PdfDocument, index: int, dpi: float):
    page = doc[index]
    try:
        return page.render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        page.close()


def _overlaps(a, b, share: float) -> bool:
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    return w * h / area >= share


# ---------------------------------------------------------------- planning


def plan_page(doc: pdfium.PdfDocument, page, index: int, settings: Settings, script_hint: str | None = None) -> PagePlan:
    t0 = time.time()
    text = read_page(doc, index)
    plan = PagePlan(index=index, text=text)
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    top_edge = text.bottom + text.height

    if any(w.text.strip() for w in text.words):
        plan.root = pageedit.analyse(page)
        plan.segments = [
            (x0 - text.left, top_edge - y1, x1 - text.left, top_edge - y0)
            for x0, y0, x1, y1 in pageedit.segments(plan.root)
        ]
    if settings.layout in ("drawing", "document"):
        plan.drawing = settings.layout == "drawing"
    else:
        plan.drawing = len(plan.segments) >= 40
    plan.blocks = group_words(text.words, "text", paragraphs=not plan.drawing)

    mixed = any(non_latin(w.text) for w in text.words)
    for b in plan.blocks:
        if mixed:
            b.translate = non_latin(b.text)  # only the Chinese (or other non-Latin) labels
        else:
            b.translate = settings.source_lang != settings.target_lang and needs_translation(b.text)
    if any(b.translate for b in plan.blocks):
        _choose_operators(plan)

    _ocr(plan, doc, settings, rotation, script_hint)
    plan.todo = [i for i, b in enumerate(plan.blocks) if b.translate]
    plan.seconds = time.time() - t0
    return plan


def _choose_operators(plan: PagePlan) -> None:
    """Pick the text operators that draw the blocks being translated."""
    text = plan.text
    blocks = plan.blocks
    top_edge = text.bottom + text.height
    boxes = np.array([(b.x0, b.top, b.x1, b.bottom) for b in blocks], dtype=float)
    pad = np.array([0.35 * b.size for b in blocks])
    grown = boxes + np.stack([-pad, -pad, pad, pad], axis=1)
    area = np.maximum((boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1]), 1e-6)
    translate = np.array([b.translate for b in blocks])
    hits = np.zeros(len(blocks), dtype=int)

    for node, k, op in pageedit.text_ops(plan.root):
        if not op.glyphs:
            continue
        x0, y0, x1, y1 = op.bbox
        box = (x0 - text.left, top_edge - y1, x1 - text.left, top_edge - y0)
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        inside = (grown[:, 0] <= cx) & (cx <= grown[:, 2]) & (grown[:, 1] <= cy) & (cy <= grown[:, 3])
        ox = np.clip(np.minimum(boxes[:, 2], box[2]) - np.maximum(boxes[:, 0], box[0]), 0, None)
        oy = np.clip(np.minimum(boxes[:, 3], box[3]) - np.maximum(boxes[:, 1], box[1]), 0, None)
        cand = np.nonzero(inside)[0]
        if not len(cand):
            # A long operator (a whole line drawn at once) may have its middle between blocks.
            share = ox * oy / area
            cand = np.nonzero(share > 0.5)[0]
            if not len(cand):
                continue
        best = cand[int(np.argmax((ox * oy)[cand]))]
        if not translate[best]:
            continue
        key = (id(node), k)
        plan.ops_of.setdefault(int(best), []).append(key)
        hits[best] += 1
        # The operator may also draw text of a block we keep: then that block is redrawn as it was.
        others = {int(m) for m in np.nonzero((ox * oy / area > 0.4) & ~translate)[0]}
        if others:
            plan.shared[key] = others
    for i, b in enumerate(blocks):
        if b.translate and not hits[i]:
            b.cover = True  # drawn somewhere we could not edit: cover it instead


def _ocr(plan: PagePlan, doc, settings: Settings, rotation: int, hint: str | None = None) -> None:
    mode = settings.ocr
    if mode == "off":
        return
    if not ocr.available():
        plan.notes.append("Tesseract is not installed, so scanned pages and text in images are left as they are.")
        return
    if rotation:
        return
    text = plan.text
    # A page with almost no text layer is a scan; a page whose drawing is far heavier than its
    # text layer explains usually has its labels turned into outlines (common in CAD exports).
    sparse = text.char_count < 15
    data_size = len(plan.root.data) if plan.root is not None else 0
    outlined = not sparse and data_size > 20000 and data_size / max(1, text.char_count) > 1500
    images = [im for im in text.images if (im[2] - im[0]) * (im[3] - im[1]) >= settings.min_image_area]
    if not sparse and not outlined and not images and mode != "force":
        return
    image = render_page(doc, plan.index, settings.ocr_dpi)
    if sparse and image.convert("L").getextrema()[0] > 200:
        return  # blank page
    scale = 72.0 / settings.ocr_dpi
    native = [(b.x0, b.top, b.x1, b.bottom) for b in plan.blocks]
    words = []
    if sparse or outlined or mode == "force":
        plan.scanned = sparse and text.image_coverage() > 0.35
        clean = ocr.remove_lines(image, max(40, int(settings.ocr_dpi / 5)), max(3, settings.ocr_dpi // 33))
        if not plan.drawing and settings.layout != "document":
            # A scan has no vector lines to count; a page whose ink is mostly long lines is a drawing.
            before = np.asarray(image.convert("L")) < 160
            after = np.asarray(clean) < 160
            plan.drawing = bool(before.sum()) and (before & ~after).sum() / before.sum() > 0.25
        langs = ocr.choose_langs(clean, settings.ocr_langs, hint)
        words = ocr.ocr_words(clean, scale, langs=langs, min_conf=settings.ocr_min_conf, sparse=True, weak_conf=WEAK_CONF)
        if "chi" in langs:
            han_lang = "chi_tra" if "chi_tra" in langs else "chi_sim"
            words = ocr.retry_as_chinese(clean, words, scale, langs=han_lang)
            # Headings and big labels read better at half the resolution.
            half = clean.resize((clean.width // 2, clean.height // 2), Image.LANCZOS)
            big = [w for w in ocr.ocr_words(half, scale * 2, langs=langs, min_conf=70, sparse=True) if non_latin(w.text) and w.size >= 8]
            words = _merge_passes(words, big)
            words = ocr.read_rows(clean, words, scale, langs)
    else:
        for (x0, top, x1, bottom) in images:
            base = image.crop(tuple(int(v / scale) for v in (x0, top, x1, bottom)))
            langs = ocr.choose_langs(base, settings.ocr_langs, hint)
            # Text in pictures comes in any size: a warning sign's headline is read best
            # small, a nameplate's fine print enlarged. Read at a few sizes and merge.
            factors = (0.5, 1, 2) if base.height < 1200 else (0.5, 1)
            passes = []
            for factor in factors:
                crop = base if factor == 1 else base.resize((max(1, int(base.width * factor)), max(1, int(base.height * factor))), Image.LANCZOS)
                got = ocr.ocr_words(crop, scale / factor, offset=(x0, top), langs=langs, min_conf=settings.ocr_min_conf, sparse=True, weak_conf=WEAK_CONF)
                if "chi" in langs:
                    got = ocr.retry_as_chinese(crop, got, scale / factor, offset=(x0, top), langs="chi_tra" if "chi_tra" in langs else "chi_sim")
                passes.append(_keep_supported(got, settings.ocr_min_conf))
            words += _best_labels(passes)
    words = [w for w in words if not any(_overlaps((w.x0, w.top, w.x1, w.bottom), nb, 0.3) for nb in native)]
    words = _keep_supported(words, settings.ocr_min_conf)
    if any(non_latin(w.text) for w in words):
        # Mixed Chinese and English: only the Chinese words are covered and replaced. English,
        # part numbers and values stay as they are in the picture (OCR could misread them);
        # they are kept as obstacles so the English does not run over them.
        foreign = [w for w in words if non_latin(w.text)]
        foreign += _sandwiched(words)
        inside = {id(w) for w in foreign}
        for b in group_words([w for w in words if id(w) not in inside], "ocr", paragraphs=False):
            b.translate = False
            plan.blocks.append(b)
        found = group_words(_join_labels(foreign, _ruled(image, scale), _blank_gap(image, scale)), "ocr", paragraphs=False)
    else:
        found = group_words(words, "ocr", paragraphs=not plan.drawing)
    keep = [b for b in plan.blocks if b.source == "ocr" and not b.translate]
    for b in found:
        if sum(ch.isalpha() for ch in b.text) < (1 if has_han(b.text) else 2):
            continue
        if all(ch in ocr.LINE_LIKE or ch.isspace() for ch in b.text):
            continue  # dashes and hatching read as 一 / 二 / 三
        _clip_to_neighbours(b, keep)
        cx, cy = (b.x0 + b.x1) / 2, (b.top + b.bottom) / 2
        for (ix0, itop, ix1, ibottom) in images:
            if ix0 <= cx <= ix1 and itop <= cy <= ibottom:
                inset = 0.03 * min(ix1 - ix0, ibottom - itop)
                b.room = (ix0 + inset, itop + inset, ix1 - inset, ibottom - inset)
                break
        b.cover = True
        b.translate = True
        px = (int(b.x0 / scale), int(b.top / scale), int(b.x1 / scale), int(b.bottom / scale))
        b.bg, b.color = ocr.sample_colors(image, px)
        plan.blocks.append(b)
        plan.ocr_blocks += 1


WEAK_CONF = 30


def _merge_passes(words: list, extra: list) -> list:
    """Merge OCR words from another pass: where two readings cover the same spot, keep the better."""

    def score(w):
        doubtful_latin = not non_latin(w.text) and w.conf < 75
        return (0 if doubtful_latin else 1, w.conf)

    out = list(words)
    for e in extra:
        box = (e.x0, e.top, e.x1, e.bottom)
        clash = [i for i, w in enumerate(out) if _overlaps(box, (w.x0, w.top, w.x1, w.bottom), 0.25) or _overlaps((w.x0, w.top, w.x1, w.bottom), box, 0.25)]
        if not clash:
            out.append(e)
        elif all(score(out[i])[0] == 0 or out[i].conf < 55 for i in clash) and score(e) > max(score(out[i]) for i in clash):
            for i in sorted(clash, reverse=True):
                out.pop(i)
            out.append(e)
    return out


def _best_labels(passes: list[list]) -> list:
    """Combine OCR passes made at different sizes, label by label.

    Each pass reads some labels well and others in pieces. Chinese words are joined into
    labels per pass; where labels from different passes cover the same spot, the one with
    more confidently read characters wins. English words are merged word by word.
    """
    labels, latin = [], []
    for words in passes:
        labels += _join_labels([w for w in words if non_latin(w.text)])
        latin = _merge_passes(latin, [w for w in words if not non_latin(w.text)])

    def quality(w):
        return sum(1 for ch in w.text if non_latin(ch)) * w.conf / 100

    chosen: list = []
    for lab in sorted(labels, key=quality, reverse=True):
        box = (lab.x0, lab.top, lab.x1, lab.bottom)
        if any(_overlaps(box, (c.x0, c.top, c.x1, c.bottom), 0.25) or _overlaps((c.x0, c.top, c.x1, c.bottom), box, 0.25) for c in chosen):
            continue
        chosen.append(lab)
    latin = [w for w in latin if not any(_overlaps((w.x0, w.top, w.x1, w.bottom), (c.x0, c.top, c.x1, c.bottom), 0.5) for c in chosen)]
    return chosen + latin


def _clip_to_neighbours(b, keep: list) -> None:
    """OCR boxes are rough; trim a label's box so its cover does not hide the English beside it."""
    for k in keep:
        if min(b.bottom, k.bottom) - max(b.top, k.top) < 0.4 * min(b.bottom - b.top, k.bottom - k.top):
            continue
        mid_b, mid_k = (b.x0 + b.x1) / 2, (k.x0 + k.x1) / 2
        if mid_k > mid_b and k.x0 < b.x1:
            b.x1 = max(mid_b, k.x0 - 0.3)
        elif mid_k < mid_b and k.x1 > b.x0:
            b.x0 = min(mid_b, k.x1 + 0.3)


def _same_row(a, b) -> bool:
    size = max(a.size, b.size)
    return abs((a.top + a.bottom) / 2 - (b.top + b.bottom) / 2) < 0.45 * size


def _keep_supported(words: list, min_conf: float) -> list:
    """Keep a low-confidence Chinese word only when a confident one sits right beside it."""
    han_sizes = sorted(w.size for w in words if non_latin(w.text))
    if han_sizes:
        # A "character" far bigger than the rest is a symbol or a patch of hatching.
        limit = 2.5 * han_sizes[len(han_sizes) // 2]
        words = [w for w in words if not (non_latin(w.text) and w.size > limit and w.conf < 90)]
    strong = [w for w in words if w.conf >= min_conf and non_latin(w.text)]
    kept = []
    for w in words:
        if w.conf >= min_conf:
            kept.append(w)
            continue
        if not non_latin(w.text):
            continue  # doubtful Latin that did not read as Chinese either
        size = w.size
        if any(_same_row(w, o) and min(abs(o.x0 - w.x1), abs(w.x0 - o.x1)) < 1.2 * size for o in strong):
            kept.append(w)
    return kept


def _sandwiched(words: list) -> list:
    """English tokens that belong to a Chinese label or sentence on the same row.

    A word inside a label (至PLC输入), the note's own number in front (1.) and a closing
    bracket or full stop. Tokens with digits are left out: they keep the picture's own
    ink, since a misread re-typed in the translation would change a code or value.
    """
    import re as _re

    def small(w) -> bool:
        return len(w.text) <= 12 and not non_latin(w.text) and not any(ch in "|丨[]" for ch in w.text)

    def gap(a, b) -> float:
        return b.x0 - a.x1

    rows = sorted(words, key=lambda w: w.x0)
    taken: list = []
    for i, w in enumerate(rows):
        if not non_latin(w.text):
            continue
        # Run of short English tokens straight after this Chinese word.
        run, last = [], w
        for o in rows[i + 1 :]:
            if not _same_row(last, o) or o is last:
                continue
            g = gap(last, o)
            if g < -0.5 * last.size:
                continue
            if g > 1.2 * max(w.size, 4.0):
                break
            if non_latin(o.text):
                taken += run  # Chinese on both sides: the run is inside the sentence
                run = []
                break
            count = bool(_re.fullmatch(r"\d{1,3}", o.text))  # 第 1 张: a plain count between characters
            if not small(o) or len(run) >= 3 or (any(ch.isdigit() for ch in o.text) and not count):
                # Codes and values (T1, 10kVA, 100Ω) stay as the picture has them: taking them
                # into the label would re-type them from OCR, which can misread them.
                run = []
                break
            run.append(o)
            last = o
        else:
            o = None
    han = [w for w in words if non_latin(w.text)]
    for w in words:
        if w in taken or not small(w):
            continue
        right = any(_same_row(w, o) and -0.5 * w.size <= o.x0 - w.x1 < 1.5 * max(w.size, 4.0) for o in han)
        left = any(_same_row(w, o) and -0.5 * w.size <= w.x0 - o.x1 < 1.5 * max(w.size, 4.0) for o in han)
        punct = not any(ch.isalnum() for ch in w.text) and len(w.text) <= 3
        number = bool(_re.fullmatch(r"\d{1,2}[.)、]", w.text))
        if (punct and (left or right)) or (number and right):
            taken.append(w)
    seen, out = set(), []
    for w in taken:
        if id(w) not in seen:
            seen.add(id(w))
            out.append(w)
    return out


def _ruled(image, scale: float, offset=(0.0, 0.0)):
    """A test for whether a drawn vertical rule separates two pieces on one row.

    Table cells sit side by side with only a rule between them; their labels must not be
    joined into one. Returns blocked(a, b) for _join_labels.
    """
    import numpy as np

    dark = np.asarray(image.convert("L")) < 128
    h, w = dark.shape
    ox, oy = offset

    def blocked(a, b) -> bool:
        lo, hi = sorted((a.x1, b.x0))
        c0 = max(0, int((lo - ox) / scale) - 1)
        c1 = min(w, int((hi - ox) / scale) + 2)
        r0 = max(0, int((max(a.top, b.top) - oy) / scale))
        r1 = min(h, int((min(a.bottom, b.bottom) - oy) / scale))
        if c1 <= c0 or r1 - r0 < 3:
            return False
        cols = dark[r0:r1, c0:c1].mean(axis=0)
        return bool((cols >= 0.9).any())

    return blocked


def _blank_gap(image, scale: float):
    """A test for whether the space between two pieces on one row holds no ink."""
    import numpy as np

    dark = np.asarray(image.convert("L")) < 128
    h, w = dark.shape

    def empty(a, b) -> bool:
        lo, hi = sorted((a.x1, b.x0))
        c0, c1 = max(0, int(lo / scale) + 2), min(w, int(hi / scale) - 2)
        r0 = max(0, int(max(a.top, b.top) / scale) + 1)
        r1 = min(h, int(min(a.bottom, b.bottom) / scale) - 1)
        if c1 <= c0 or r1 <= r0:
            return True
        return int(dark[r0:r1, c0:c1].sum()) <= 3

    return empty


def _join_labels(words: list, blocked=None, empty=None) -> list:
    """Join OCR pieces of one label into one word.

    Sparse OCR returns a Chinese label in fragments (张 + 工, 交流 + 接触器) whose boxes
    are rough: they overlap, include gaps, or follow the ink. Pieces that share most of
    their height and sit closer than a character apart are one label.
    """
    from dataclasses import replace as _replace

    def long_text(w) -> bool:
        return han_count(w.text) >= 4 or w.text.endswith(("，", "、", "；"))

    n = len(words)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(n), key=lambda i: words[i].x0)
    for a_pos, i in enumerate(order):
        a = words[i]
        ha = a.bottom - a.top
        for j in order[a_pos + 1 :]:
            b = words[j]
            hb = b.bottom - b.top
            small = max(1e-6, min(ha, hb))
            reach = 0.7 * max(ha, hb, a.size, b.size)
            if long_text(a) or long_text(b):
                # Sentences (notes) come back in pieces with wider gaps; join across a gap
                # only when nothing unread lies in it, so no text is covered and lost.
                reach = 1.6 * max(a.size, b.size)
            if b.x0 - a.x1 > reach:
                break
            overlap = min(a.bottom, b.bottom) - max(a.top, b.top)
            if overlap >= 0.5 * small and b.x0 - a.x1 < reach:
                wide = b.x0 - a.x1 > 0.7 * max(ha, hb, a.size, b.size)
                if (blocked is None or not blocked(a, b)) and not (wide and empty is not None and not empty(a, b)):
                    parent[find(j)] = find(i)
    groups: dict[int, list] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(words[i])
    out = []
    for g in groups.values():
        g.sort(key=lambda w: w.x0)
        text = ""
        prev = None
        for w in g:
            if prev is not None and w.text in prev.text and _overlaps((w.x0, w.top, w.x1, w.bottom), (prev.x0, prev.top, prev.x1, prev.bottom), 0.6):
                continue  # the same character read twice (overlapping boxes)
            text = join(text, w.text) if text else w.text
            prev = w
        sizes = sorted(w.size for w in g if non_latin(w.text)) or [g[0].size]
        out.append(
            _replace(
                g[0],
                x0=min(w.x0 for w in g),
                top=min(w.top for w in g),
                x1=max(w.x1 for w in g),
                bottom=max(w.bottom for w in g),
                text=text,
                size=sizes[len(sizes) // 2],
                conf=min(w.conf for w in g),
            )
        )
    return out


# ---------------------------------------------------------------- translating


def translate_plans(plans: list[PagePlan], translator: Translator, glossary: seg.Glossary, progress=None) -> None:
    requests: list[str] = []
    for plan in plans:
        for i in plan.todo:
            b = plan.blocks[i]
            masked = seg.mask(b.text)
            plan.masked[i] = masked
            direct = glossary.direct(masked.text)
            if direct is not None:
                plan.result[i] = masked.restore(direct)[0]
                continue
            plan.source[i] = masked.text
            requests.append(masked.text)
    unique = list(dict.fromkeys(requests))
    translator.hints = glossary.hints(unique)
    translator.context = "drawing" if any(p.drawing for p in plans) else ""
    done = dict(zip(unique, translator.translate(unique, progress=progress))) if unique else {}
    for plan in plans:
        for i, src in plan.source.items():
            plan.result[i] = plan.masked[i].restore(done.get(src, src))[0]
        settle(plan)


def settle(plan: PagePlan) -> None:
    """After translating: decide which operators go and what is drawn.

    A label that came back untranslated (the model kept the Chinese) is left in
    the file as it was, rather than redrawn in a font that may not have its glyphs.
    """
    for i in list(plan.todo):
        b = plan.blocks[i]
        result = plan.result.get(i, "")
        if " ".join(result.split()) == " ".join(b.text.split()) and non_latin(result):
            b.translate = False
    plan.remove = set()
    plan.redraw = set()
    for i, keys in plan.ops_of.items():
        if plan.blocks[i].translate:
            for key in keys:
                plan.remove.add(key)
                plan.redraw |= plan.shared.get(key, set())
    plan.redraw = {i for i in plan.redraw if not plan.blocks[i].translate}
    for i in plan.redraw:
        plan.result[i] = plan.blocks[i].text
    plan.todo = [i for i, b in enumerate(plan.blocks) if b.translate] + sorted(plan.redraw)


def fit_plans(plans: list[PagePlan], translator: Translator) -> int:
    """Fit every translation; shorten what does not fit. Returns how many labels were shortened."""
    overflow: list[tuple[PagePlan, int]] = []
    for plan in plans:
        plan.geometry = pw.PageGeometry.build(plan.text.width, plan.text.height, plan.blocks, plan.segments)
        plan.fits = []
        for k, i in enumerate(plan.todo):
            b = plan.blocks[i]
            text = plan.result.get(i, b.text)
            room = pw.find_room(plan.geometry, b, i)
            f = pw.fit(b, text, room)
            if not f.fits and b.translate:
                short = seg.abbreviate(text)
                if short != text:
                    f2 = pw.fit(b, short, room)
                    if f2.overflow < f.overflow:
                        f = f2
                        plan.result[i] = short
            plan.fits.append(f)
            if not f.fits and b.translate:
                overflow.append((plan, k))
    changed = 0
    if overflow:
        asked = [(plan.fits[k].text, max(3, plan.fits[k].budget)) for plan, k in overflow]
        shorter = translator.shorten(asked)
        for (plan, k), new in zip(overflow, shorter):
            f = plan.fits[k]
            i = plan.todo[k]
            room = pw.find_room(plan.geometry, f.block, i)
            codes = plan.masked[i].codes if i in plan.masked else []
            best = pw.fit(f.block, f.text, room, min_ratio=0.55)
            if new and new != f.text and all(c in new for c in codes):
                f2 = pw.fit(f.block, new, room, min_ratio=0.55)
                if f2.overflow < f.overflow and (f2.fits or f2.overflow < best.overflow):
                    best = f2
                    plan.result[i] = new
                    changed += 1
            plan.fits[k] = best
    for plan in plans:
        plan.fits = [pw.squeeze(f) for f in plan.fits]
    return changed


# ---------------------------------------------------------------- writing


def write_plans(plans: list[PagePlan], writer: PdfWriter) -> None:
    drawn = [p for p in plans if p.fits or p.remove]
    if not drawn:
        return
    overlay = pw.render_overlay_pages([(p.text.width, p.text.height, p.fits) for p in drawn])
    reader = PdfReader(io.BytesIO(overlay))
    for k, plan in enumerate(drawn):
        page = writer.pages[plan.index]
        if plan.remove:
            pageedit.remove_text(page, writer, plan.root, lambda node, i, op, _r=plan.remove: (id(node), i) in _r)
        if plan.fits:
            form = pageedit.form_from_page(reader.pages[k], writer)
            pageedit.append_form(page, writer, form, (1.0, 0.0, 0.0, 1.0, plan.text.left, plan.text.bottom))


def translate_pdf(
    src: str | Path,
    dst: str | Path,
    settings: Settings,
    translator: Translator,
    on_event: EventFn | None = None,
    pages: str | None = None,
    preview_dir: str | Path | None = None,
    preview_dpi: int = 110,
    should_cancel: Callable[[], bool] | None = None,
    dual: bool = False,
) -> dict:
    emit = on_event or (lambda e: None)
    src = Path(src)
    reader = PdfReader(str(src))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ValueError("This PDF is password protected.") from exc
    total = len(reader.pages)
    selected = parse_pages(pages, total)
    position = {index: n for n, index in enumerate(selected)}
    preview = Path(preview_dir) if preview_dir else None
    if preview:
        preview.mkdir(parents=True, exist_ok=True)

    glossary = seg.Glossary.load(settings.glossary)
    writer = PdfWriter(clone_from=reader)
    doc = pdfium.PdfDocument(str(src))
    stats = {
        "pages": total, "translated_pages": 0, "blocks": 0, "ocr_blocks": 0, "kept": 0, "glossary": 0,
        "model": 0, "shortened": 0, "seconds": 0.0, "warnings": [], "native": pageedit.content.native_available(),
    }
    started = time.time()
    emit({"type": "start", "pages": total, "selected": [i + 1 for i in selected], "translator": translator.describe()})
    chunk = max(1, settings.pages_per_chunk)
    hint = "Han" if settings.source_lang.lower().startswith("zh") else None

    try:
        for c0 in range(0, len(selected), chunk):
            plans: list[PagePlan] = []
            for index in selected[c0 : c0 + chunk]:
                if should_cancel and should_cancel():
                    raise Cancelled()
                emit({"type": "page_start", "page": index + 1, "position": position[index] + 1, "count": len(selected)})
                try:
                    plan = plan_page(doc, writer.pages[index], index, settings, hint)
                except Exception as exc:  # keep going with the rest of the document
                    log.exception("Could not read page %s", index + 1)
                    emit({"type": "page_error", "page": index + 1, "message": f"Could not read this page: {exc}"})
                    continue
                for note in plan.notes:
                    if note not in stats["warnings"]:
                        stats["warnings"].append(note)
                        emit({"type": "warning", "message": note})
                emit({
                    "type": "page_analyzed", "page": index + 1, "blocks": len(plan.todo),
                    "ocr_blocks": plan.ocr_blocks, "scanned": plan.scanned,
                })
                plans.append(plan)
                if hint is None and any(has_han(w.text) for w in plan.text.words):
                    hint = "Han"  # pictures and scans in this document are read for Chinese too
            if not plans:
                continue

            def progress(done: int, count: int, _page=plans[0].index + 1) -> None:
                emit({"type": "page_progress", "page": _page, "done": done, "total": count})

            t1 = time.time()
            translate_plans(plans, translator, glossary, progress)
            stats["shortened"] += fit_plans(plans, translator)
            write_plans(plans, writer)
            share = (time.time() - t1) / len(plans)

            for plan in plans:
                index = plan.index
                translated = [i for i in plan.todo if plan.blocks[i].translate]
                stats["translated_pages"] += 1
                stats["blocks"] += len(translated)
                stats["ocr_blocks"] += plan.ocr_blocks
                stats["kept"] += sum(1 for b in plan.blocks if b.source == "text" and not b.translate)
                stats["glossary"] += sum(1 for i in translated if i not in plan.source)
                stats["model"] += sum(1 for i in translated if i in plan.source)
                changes = []
                for f, i in zip(plan.fits, plan.todo):
                    b = plan.blocks[i]
                    if not b.translate:
                        continue
                    changes.append({
                        **b.to_dict(), "translation": plan.result.get(i, b.text),
                        "via": "model" if i in plan.source else "glossary",
                        "fit": {"size": round(f.size, 2), "scale": round(f.scale, 2), "lines": len(f.lines)},
                    })
                event = {
                    "type": "page_done", "page": index + 1, "position": position[index] + 1, "count": len(selected),
                    "blocks": len(translated), "ocr_blocks": plan.ocr_blocks, "scanned": plan.scanned,
                    "seconds": round(plan.seconds + share, 2), "segments": changes,
                }
                if preview:
                    one = PdfWriter()
                    one.add_page(writer.pages[index])
                    buf = io.BytesIO()
                    one.write(buf)
                    pdoc = pdfium.PdfDocument(buf.getvalue())
                    render_page(pdoc, 0, preview_dpi).save(preview / f"translated-{index + 1}.png")
                    pdoc.close()
                emit(event)
    finally:
        doc.close()

    if dual:
        out = PdfWriter()
        original = PdfReader(str(src))
        for index in selected:
            out.add_page(original.pages[index])
            out.add_page(writer.pages[index])
        writer = out
    elif len(selected) != total:
        keep = set(selected)
        for index in reversed(range(total)):
            if index not in keep:
                writer.remove_page(index)
    writer.add_metadata({"/Producer": "Layglot", "/LayglotTarget": settings.target_lang})
    with open(dst, "wb") as fh:
        writer.write(fh)
    stats["seconds"] = round(time.time() - started, 2)
    stats["requests"] = getattr(translator, "requests", 0)
    emit({"type": "done", **stats})
    return stats


def render_previews(src: str | Path, preview_dir: str | Path, dpi: int = 110) -> int:
    """Render every page of the original document to PNG for the web client."""
    preview = Path(preview_dir)
    preview.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(src))
    try:
        for i in range(len(doc)):
            render_page(doc, i, dpi).save(preview / f"original-{i + 1}.png")
        return len(doc)
    finally:
        doc.close()


__all__ = ["translate_pdf", "render_previews", "parse_pages", "Cancelled", "TranslationError"]
