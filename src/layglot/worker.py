"""Engine side of the Rust server (`layglot-server`).

The server handles HTTP, uploads, the job queue, access tokens and clean-up. For the work
itself it starts this module as a child process, one per document:

    python -m layglot worker info              # one JSON object: version, model, OCR, ...
    python -m layglot worker prepare JOB_DIR   # render original page previews, print page count
    python -m layglot worker run JOB_DIR       # translate, one JSON event per line on stdout

JOB_DIR holds source.pdf; results go to translated.pdf and pages/*.png in the same folder.
Settings come from the same LAYGLOT_* environment variables as everywhere else. SIGTERM
or a file named `cancel` in JOB_DIR (written when a job is stopped from the web client)
ends the run before the next page.
"""

from __future__ import annotations

import json
import logging
import signal
import sys
from pathlib import Path

from . import __version__
from .config import Settings

log = logging.getLogger(__name__)


def _out(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def info(settings: Settings) -> int:
    from .pdf import content, ocr

    _out({
        "name": "Layglot",
        "version": __version__,
        "target_lang": settings.target_lang,
        "target_name": settings.target_name,
        "backend": settings.backend,
        "model": settings.model if settings.backend == "openai" else settings.backend,
        "ocr": ocr.available() and settings.ocr != "off",
        "native": content.native_available(),
    })
    return 0


def prepare(settings: Settings, job_dir: Path) -> int:
    from .pipeline import render_previews

    try:
        pages = render_previews(job_dir / "source.pdf", job_dir / "pages")
    except Exception as exc:
        _out({"type": "error", "message": f"Could not open this PDF: {exc}"})
        return 1
    _out({"type": "prepared", "pages": pages})
    return 0


def run(settings: Settings, job_dir: Path) -> int:
    from .pipeline import Cancelled, translate_pdf
    from .translators import make_translator

    stop = {"now": False}
    cancel_file = job_dir / "cancel"  # written by the server when the job is stopped

    def on_term(_sig, _frame):
        stop["now"] = True

    signal.signal(signal.SIGTERM, on_term)
    try:
        translate_pdf(
            job_dir / "source.pdf", job_dir / "translated.pdf", settings, make_translator(settings),
            on_event=_out, preview_dir=job_dir / "pages", should_cancel=lambda: stop["now"] or cancel_file.exists(),
        )
    except Cancelled:
        _out({"type": "cancelled"})
        return 0
    except Exception as exc:  # reported to the web client as the job's error
        log.exception("Translation failed")
        _out({"type": "error", "message": str(exc)})
        return 1
    return 0


def main(action: str, job_dir: str | None, settings: Settings) -> int:
    if action == "info":
        return info(settings)
    if not job_dir:
        print("worker prepare/run needs a job folder", file=sys.stderr)
        return 2
    folder = Path(job_dir)
    if action == "prepare":
        return prepare(settings, folder)
    return run(settings, folder)
