"""Build the translation results shown on the landing page and the Results page.

It translates the sample documents from tests/ (five sheets of Chinese electrical drawings
and a short multilingual manual), saves before/after pictures and close-ups, checks the
output (Chinese left in the text layer, part numbers and English labels kept) and writes
docs/results/results.json.

With no model given, a stand-in model server from the tests is used. Its answers are fixed,
so those pictures show what Layglot does to the page (what is replaced, kept, fitted and
read by OCR), not how well a model translates. The JSON and the site say so.

Run it against a real model to publish real translations:

    python docs/scripts/make_results.py --api-base http://localhost:11434/v1 --model qwen2.5:7b-instruct
    python docs/scripts/make_results.py --api-base http://127.0.0.1:8080/v1 --model qwen2.5-7b-instruct \
        --concurrency 1 --timeout 1500    # a CPU-only llama.cpp server answers one request at a time
    python docs/scripts/make_results.py --api-base http://gpu-box:8000/v1 --model Qwen3.5-122B-A10B \
        --extra-body '{"chat_template_kwargs": {"enable_thinking": false}}'

Needs: pip install -e ".[dev]" ./native, Tesseract with chi_sim, and the fonts the test
documents use (fonts-noto-cjk, fonts-wqy-zenhei on Debian/Ubuntu).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

import pypdfium2
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from layglot import __version__  # noqa: E402
from layglot.config import Settings  # noqa: E402
from layglot.pdf import content  # noqa: E402
from layglot.pipeline import translate_pdf  # noqa: E402
from layglot.text import has_han  # noqa: E402
from layglot.translators import make_translator  # noqa: E402

IMAGES = ROOT / "docs" / "public" / "results"
DATA = ROOT / "docs" / "results" / "results.json"

# Codes and English labels on the sample drawings that must come out exactly as they went in.
KEEP = ["QF1", "KM1", "KA1", "FU1", "XT1", "NXB-63 3P C32", "AC380V", "24VDC", "MAIN CIRCUIT", "PE"]

SHEETS = [
    {"page": 1, "title": "Power circuit, vector drawing",
     "about": "Labels in three kinds of Chinese font, text along wires, a reused symbol, the parts list and title block."},
    {"page": 2, "title": "Control circuit, vector drawing",
     "about": "Small labels between wires, vertical cabinet names and notes."},
    {"page": 3, "title": "Scanned copy of sheet 1",
     "about": "No text layer at all: everything is read by OCR, painted over and replaced."},
    {"page": 4, "title": "Sheet with pictures",
     "about": "A nameplate photo and warning signs with Chinese inside the pictures."},
    {"page": 5, "title": "CAD text turned into outlines",
     "about": "Every label is drawn as vector outlines (SHX fonts), so it is read with OCR."},
]

# Close-ups, as fractions of the page: (left, top, right, bottom)
CROPS = [
    {"page": 1, "box": (0.75, 0.035, 0.98, 0.17), "title": "Parts list",
     "about": "Read cell by cell. Part numbers stay the original PDF text; only the Chinese cells change."},
    {"page": 1, "box": (0.49, 0.14, 0.76, 0.56), "title": "Control circuit labels",
     "about": "Designators and wire numbers are untouched. Each Chinese label gets the room up to the next wire."},
    {"page": 1, "box": (0.63, 0.835, 0.985, 0.97), "title": "Title block",
     "about": "Each cell is translated on its own and never crosses a table rule."},
    {"page": 3, "box": (0.63, 0.835, 0.985, 0.97), "title": "The same title block on the scan",
     "about": "Chinese is painted over with the paper colour and redrawn; codes and dates keep the scan's own ink."},
    {"page": 4, "box": (0.635, 0.18, 0.85, 0.64), "title": "Not solved yet: some Chinese in pictures",
     "about": "Most of the nameplate and sign is translated, but two short labels are missed by OCR and stay in Chinese.",
     "gap": True},
]


def render(pdf: pypdfium2.PdfDocument, index: int, scale: float) -> Image.Image:
    return pdf[index].render(scale=scale).to_pil().convert("RGB")


def save(img: Image.Image, name: str) -> str:
    img.save(IMAGES / name, "WEBP", quality=82, method=6)
    return f"/results/{name}"


def page_text(pdf: pypdfium2.PdfDocument, index: int) -> str:
    return pdf[index].get_textpage().get_text_range()


def run(src: Path, out: Path, settings: Settings) -> dict:
    events: list[dict] = []
    stats = translate_pdf(src, out, settings, make_translator(settings), on_event=events.append)
    segments = [s for e in events if e["type"] == "page_done" for s in e.get("segments", [])]
    stats["examples"] = [
        {"source": s.get("text", ""), "translation": s.get("translation", ""), "via": s.get("via")}
        for s in segments if has_han(s.get("text", "")) and s.get("text") != s.get("translation")
    ]
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api-base", help="OpenAI-compatible endpoint of a real model")
    ap.add_argument("--model", help="Model name on that endpoint")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--extra-body", help="JSON merged into each request")
    ap.add_argument("--label", help="How to name the model on the site (default: the model name)")
    ap.add_argument("--concurrency", type=int, help="Requests sent at the same time (1 for a CPU-only server)")
    ap.add_argument("--timeout", type=float, help="Seconds to wait for one request (raise it for slow servers)")
    ap.add_argument("--note", help="A sentence or two shown with the results: the hardware, what the model got wrong")
    args = ap.parse_args()

    IMAGES.mkdir(parents=True, exist_ok=True)
    DATA.parent.mkdir(parents=True, exist_ok=True)
    for old in IMAGES.glob("*.webp"):
        old.unlink()

    stand_in = not args.api_base
    server = None
    if stand_in:
        import fake_model_server

        server = fake_model_server.serve(0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        api_base, model = f"http://127.0.0.1:{server.server_address[1]}/v1", "stand-in"
    else:
        api_base, model = args.api_base, args.model or "default"
    settings = Settings(
        api_base=api_base, model=model, api_key=args.api_key, cache=False,
        extra_body=json.loads(args.extra_body) if args.extra_body else {},
    )
    if args.concurrency:
        settings = settings.merged(concurrency=args.concurrency)
    if args.timeout:
        settings = settings.merged(request_timeout=args.timeout)

    import make_sample
    import make_schematics

    work = Path(tempfile.mkdtemp(prefix="layglot-results-"))
    drawings, manual = work / "drawings.pdf", work / "manual.pdf"
    make_schematics.build(drawings)
    make_sample.build(manual)

    t0 = time.time()
    d_stats = run(drawings, work / "drawings.en.pdf", settings.merged(source_lang="zh"))
    m_stats = run(manual, work / "manual.en.pdf", settings)
    elapsed = round(time.time() - t0, 1)
    if server:
        server.shutdown()

    before, after = pypdfium2.PdfDocument(str(drawings)), pypdfium2.PdfDocument(str(work / "drawings.en.pdf"))
    sheets = []
    for sheet in SHEETS:
        i = sheet["page"] - 1
        sheets.append({
            **sheet,
            "before": save(render(before, i, 1.1), f"sheet{sheet['page']}-before.webp"),
            "after": save(render(after, i, 1.1), f"sheet{sheet['page']}-after.webp"),
            "chinese_left_in_text_layer": len(re.findall(r"[\u3400-\u9fff]", page_text(after, i))),
        })
    crops = []
    for k, crop in enumerate(CROPS, 1):
        i = crop["page"] - 1
        images = []
        for pdf, side in ((before, "before"), (after, "after")):
            img = render(pdf, i, 3.0)
            w, h = img.size
            l, t, r, b = crop["box"]
            images.append(save(img.crop((int(l * w), int(t * h), int(r * w), int(b * h))), f"closeup{k}-{side}.webp"))
        crops.append({**crop, "box": list(crop["box"]), "before": images[0], "after": images[1]})

    # The checks shown as evidence: codes and English labels in, the same codes and labels out.
    text_in = "".join(page_text(before, i) for i in range(2))
    text_out = "".join(page_text(after, i) for i in range(2))
    kept = [{"text": k, "before": text_in.count(k), "after": text_out.count(k)} for k in KEEP if k in text_in]

    m_before, m_after = pypdfium2.PdfDocument(str(manual)), pypdfium2.PdfDocument(str(work / "manual.en.pdf"))
    manual_pages = []
    for i in range(len(m_before)):
        manual_pages.append({
            "page": i + 1,
            "before": save(render(m_before, i, 1.2), f"manual{i + 1}-before.webp"),
            "after": save(render(m_after, i, 1.2), f"manual{i + 1}-after.webp"),
        })

    def summary(s: dict) -> dict:
        keys = ["pages", "translated_pages", "blocks", "ocr_blocks", "kept", "glossary", "model", "shortened", "seconds", "requests"]
        return {k: s.get(k) for k in keys}

    result = {
        "generated": date.today().isoformat(),
        "layglot": __version__,
        "rust_scanner": content.native_available(),
        "model": {"name": args.label or model, "stand_in": stand_in, "note": args.note or ""},
        "seconds": elapsed,
        "drawings": {
            "source": "tests/make_schematics.py (generated A3 sheets that copy what CAD exports look like)",
            "stats": summary(d_stats),
            "sheets": sheets,
            "closeups": crops,
            "kept": kept,
            "examples": d_stats["examples"][:40],
        },
        "manual": {
            "source": "tests/make_sample.py (German, Spanish and French pages, a table, a picture and a scan)",
            "stats": summary(m_stats),
            "pages": manual_pages,
        },
    }
    DATA.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {DATA.relative_to(ROOT)} and {len(list(IMAGES.glob('*.webp')))} pictures in {elapsed}s"
          + (" (stand-in model: layout only, not translation quality)" if stand_in else f" with {model}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
