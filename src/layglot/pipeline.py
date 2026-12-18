"""Translate a PDF page by page, reporting progress as events."""

from __future__ import annotations

import io
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter, Transformation

from .config import Settings
from .pdf import ocr
from .pdf.extract import PageContent, read_page
from .pdf.layout import Block, group_words
from .pdf.strip import strip_text
from .pdf.writer import render_overlay
from .translators import TranslationError, Translator

log = logging.getLogger(__name__)
EventFn = Callable[[dict], None]


class Cancelled(Exception):
    pass


@dataclass
class PagePlan:
    blocks: list[Block] = field(default_factory=list)
    scanned: bool = False
    ocr_blocks: int = 0
    strip: bool = True
    notes: list[str] = field(default_factory=list)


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


def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float], share: float) -> bool:
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    return w * h / area >= share


def plan_page(content: PageContent, doc: pdfium.PdfDocument, index: int, settings: Settings, rotation: int) -> PagePlan:
    plan = PagePlan()
    mode = settings.ocr
    can_ocr = mode != "off" and ocr.available() and rotation % 360 == 0
    if mode != "off" and not ocr.available():
        plan.notes.append("Tesseract is not installed, so scanned pages and text in images are left as they are.")

    scanned = content.char_count < 15 and content.image_coverage() > 0.35
    force = mode == "force"
    native = [] if force else group_words(content.words, "text")
    plan.scanned = (scanned or force) and can_ocr

    needs_render = can_ocr and (plan.scanned or content.images)
    image = None
    scale = 72.0 / settings.ocr_dpi
    if needs_render:
        image = render_page(doc, index, settings.ocr_dpi)

    # Text from the PDF's own text layer. Where it sits on top of a picture (for example an
    # invisible OCR layer on a scan), the original is part of the picture, so cover it.
    if image is not None:
        for b in native:
            box = (b.x0, b.top, b.x1, b.bottom)
            if any(_overlaps(box, img, 0.5) for img in content.images):
                b.cover = True
                px = tuple(int(v / scale) for v in box)
                b.bg, _ = ocr.sample_colors(image, px)  # type: ignore[arg-type]
    plan.blocks.extend(native)
    if content.rotated_chars:
        plan.strip = False  # rotated text cannot be redrawn yet, so keep it and cover what we replace
        for b in native:
            b.cover = True

    if image is None:
        return plan

    page_langs = None
    if plan.scanned:
        langs = ocr.choose_langs(image, settings.ocr_langs)
        words = ocr.ocr_words(image, scale, langs=langs, min_conf=settings.ocr_min_conf)
        ocr_blocks = group_words(words, "ocr")
        page_langs = langs
    else:
        ocr_blocks = []
        native_boxes = [(b.x0, b.top, b.x1, b.bottom) for b in native]
        for (x0, top, x1, bottom) in content.images:
            if (x1 - x0) * (bottom - top) < settings.min_image_area:
                continue
            crop_box = tuple(int(v / scale) for v in (x0, top, x1, bottom))
            crop = image.crop(crop_box)
            factor = 2 if crop.height < 1200 else 1  # enlarge pictures so Tesseract sees enough pixels
            if factor > 1:
                crop = crop.resize((crop.width * factor, crop.height * factor), Image.LANCZOS)
            if page_langs is None:
                page_langs = ocr.choose_langs(crop, settings.ocr_langs)
            words = ocr.ocr_words(
                crop, scale / factor, offset=(x0, top), langs=page_langs,
                min_conf=settings.ocr_min_conf, sparse=True,
            )
            words = [w for w in words if not any(_overlaps((w.x0, w.top, w.x1, w.bottom), nb, 0.3) for nb in native_boxes)]
            ocr_blocks.extend(group_words(words, "ocr"))

    for b in ocr_blocks:
        if sum(ch.isalpha() for ch in b.text) < 2:
            continue
        b.cover = True
        px = (int(b.x0 / scale), int(b.top / scale), int(b.x1 / scale), int(b.bottom / scale))
        b.bg, b.color = ocr.sample_colors(image, px)
        plan.blocks.append(b)
        plan.ocr_blocks += 1
    return plan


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
    preview = Path(preview_dir) if preview_dir else None
    if preview:
        preview.mkdir(parents=True, exist_ok=True)

    writer = PdfWriter(clone_from=reader)
    doc = pdfium.PdfDocument(str(src))
    stats = {"pages": total, "translated_pages": 0, "blocks": 0, "ocr_blocks": 0, "seconds": 0.0, "warnings": []}
    started = time.time()
    emit({"type": "start", "pages": total, "selected": [i + 1 for i in selected], "translator": translator.describe()})

    try:
        with pdfplumber.open(str(src)) as plumber:
            for n, index in enumerate(selected):
                if should_cancel and should_cancel():
                    raise Cancelled()
                t0 = time.time()
                emit({"type": "page_start", "page": index + 1, "position": n + 1, "count": len(selected)})
                page = writer.pages[index]
                rotation = int(page.get("/Rotate", 0) or 0)
                try:
                    content = read_page(plumber.pages[index])
                    plan = plan_page(content, doc, index, settings, rotation)
                except Exception as exc:  # keep going with the rest of the document
                    log.exception("Could not read page %s", index + 1)
                    emit({"type": "page_error", "page": index + 1, "message": f"Could not read this page: {exc}"})
                    continue
                for note in plan.notes:
                    if note not in stats["warnings"]:
                        stats["warnings"].append(note)
                        emit({"type": "warning", "message": note})
                emit({
                    "type": "page_analyzed", "page": index + 1, "blocks": len(plan.blocks),
                    "ocr_blocks": plan.ocr_blocks, "scanned": plan.scanned,
                })

                def progress(done: int, count: int, _page=index + 1) -> None:
                    emit({"type": "page_progress", "page": _page, "done": done, "total": count})

                texts = [b.text for b in plan.blocks]
                translated = translator.translate(texts, progress=progress) if texts else []

                if plan.blocks:
                    if plan.strip:
                        strip_text(page, writer)
                    mb = page.mediabox
                    overlay = render_overlay(float(mb.width), float(mb.height), plan.blocks, translated)
                    overlay_page = PdfReader(io.BytesIO(overlay)).pages[0]
                    page.merge_transformed_page(
                        overlay_page, Transformation().translate(float(mb.left), float(mb.bottom))
                    )
                stats["translated_pages"] += 1
                stats["blocks"] += len(plan.blocks)
                stats["ocr_blocks"] += plan.ocr_blocks

                event = {
                    "type": "page_done", "page": index + 1, "position": n + 1, "count": len(selected),
                    "blocks": len(plan.blocks), "ocr_blocks": plan.ocr_blocks, "scanned": plan.scanned,
                    "seconds": round(time.time() - t0, 2),
                    "segments": [
                        {**b.to_dict(), "translation": t} for b, t in zip(plan.blocks, translated)
                    ],
                }
                if preview:
                    one = PdfWriter()
                    one.add_page(page)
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
