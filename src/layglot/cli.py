"""Command line: `layglot translate`, `layglot serve`, `layglot doctor`."""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from . import __version__
from .config import Settings


def _settings(args) -> Settings:
    s = Settings.from_env()
    extra = None
    if getattr(args, "extra_body", None):
        extra = json.loads(args.extra_body)
    return s.merged(
        backend=getattr(args, "backend", None),
        api_base=getattr(args, "api_base", None),
        api_key=getattr(args, "api_key", None),
        model=getattr(args, "model", None),
        extra_body=extra,
        ocr=getattr(args, "ocr", None),
        ocr_langs=getattr(args, "ocr_langs", None),
        target_lang=getattr(args, "target", None),
        source_lang=getattr(args, "source", None),
        glossary=getattr(args, "glossary", None),
        layout=getattr(args, "layout", None),
        concurrency=getattr(args, "concurrency", None),
        cache=False if getattr(args, "no_cache", False) else None,
        host=getattr(args, "host", None),
        port=getattr(args, "port", None),
        data_dir=Path(args.data_dir).expanduser() if getattr(args, "data_dir", None) else None,
        access_token=getattr(args, "token", None),
        workers=getattr(args, "workers", None),
    )


def _model_args(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("model")
    g.add_argument("--backend", choices=["openai", "echo"], help="openai = any OpenAI-compatible server (default); echo = no translation, for testing")
    g.add_argument("--api-base", help="OpenAI-compatible base URL, e.g. http://localhost:11434/v1 (env LAYGLOT_API_BASE)")
    g.add_argument("--api-key", help="API key if the server needs one (env LAYGLOT_API_KEY)")
    g.add_argument("--model", help="Model name (env LAYGLOT_MODEL)")
    g.add_argument("--extra-body", help='JSON merged into each request, e.g. \'{"chat_template_kwargs":{"enable_thinking":false}}\'')
    g.add_argument("--source", help="Source language if known, e.g. zh (default: detect). zh also makes scans and pictures read as Chinese")
    g.add_argument("--target", help="Target language code (default en). Other targets work but are less tested")
    g.add_argument("--concurrency", type=int, help="Translation requests sent at the same time (default 4)")
    g.add_argument("--no-cache", action="store_true", help="Do not reuse or store translations")
    d = p.add_argument_group("drawings")
    d.add_argument("--glossary", help="'electrical' (built in, default), CSV files (source,target) separated by commas, or 'none'")
    d.add_argument("--layout", choices=["auto", "drawing", "document"], help="drawing: one block per label; document: join lines into paragraphs; auto decides per page")
    o = p.add_argument_group("OCR")
    o.add_argument("--ocr", choices=["auto", "off", "force"], help="auto: scanned pages and pictures (default); force: OCR every page")
    o.add_argument("--ocr-langs", help="Tesseract languages, e.g. deu+fra. Default: detect by script")


class _Progress:
    def __init__(self, quiet: bool):
        self.quiet = quiet

    def __call__(self, e: dict) -> None:
        if self.quiet:
            return
        t = e["type"]
        if t == "start":
            print(f"Translating {len(e['selected'])} of {e['pages']} pages with {e['translator']}", file=sys.stderr)
        elif t == "page_analyzed":
            extra = " (scanned)" if e["scanned"] else (f", {e['ocr_blocks']} from pictures" if e["ocr_blocks"] else "")
            print(f"  page {e['page']}: {e['blocks']} blocks{extra}", end="" if sys.stderr.isatty() else "\n", file=sys.stderr, flush=True)
        elif t == "page_progress" and e["total"] and sys.stderr.isatty():
            print(f"\r  page {e['page']}: {e['done']}/{e['total']} blocks translated   ", end="", file=sys.stderr, flush=True)
        elif t == "page_done":
            print(f"{chr(13) if sys.stderr.isatty() else ''}  page {e['page']}: done in {e['seconds']}s ({e['blocks']} blocks)        ", file=sys.stderr)
        elif t in ("warning", "page_error"):
            print(f"\n  note: {e['message']}", file=sys.stderr)
        elif t == "done":
            print(f"Finished in {e['seconds']}s", file=sys.stderr)
        elif t == "error":
            print(f"Error: {e['message']}", file=sys.stderr)


def cmd_translate(args) -> int:
    src = Path(args.input)
    if not src.exists():
        print(f"No such file: {src}", file=sys.stderr)
        return 2
    out = Path(args.output) if args.output else src.with_name(f"{src.stem}.en.pdf")
    if args.server:
        return _remote_translate(args, src, out)
    from .pipeline import translate_pdf
    from .translators import TranslationError, make_translator

    settings = _settings(args)
    try:
        translate_pdf(
            src, out, settings, make_translator(settings), on_event=_Progress(args.quiet),
            pages=args.pages, dual=args.dual,
        )
    except TranslationError as exc:
        print(f"\nTranslation failed: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
    print(out)
    return 0


def _remote_translate(args, src: Path, out: Path) -> int:
    """Send the file to a Layglot server on the network and download the result."""
    base = args.server.rstrip("/")
    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{src.name}\"\r\n"
        f"Content-Type: {mimetypes.guess_type(src.name)[0] or 'application/pdf'}\r\n\r\n"
    ).encode() + src.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"{base}/api/jobs", data=body, method="POST",
        headers={**headers, "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            job = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        print(f"Server refused the file: {exc.code} {exc.read().decode('utf-8', 'replace')}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"Could not reach {base}: {exc.reason}", file=sys.stderr)
        return 1
    progress = _Progress(args.quiet)
    req = urllib.request.Request(f"{base}/api/jobs/{job['id']}/events", headers=headers)
    status = None
    with urllib.request.urlopen(req, timeout=3600) as resp:
        for raw in resp:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:])
            progress(event)
            if event["type"] in ("done", "error", "cancelled"):
                status = event["type"]
                break
    if status != "done":
        return 1
    req = urllib.request.Request(f"{base}/api/jobs/{job['id']}/result.pdf", headers=headers)
    with urllib.request.urlopen(req, timeout=300) as resp, open(out, "wb") as fh:
        shutil.copyfileobj(resp, fh)
    print(out)
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .server import create_app

    settings = _settings(args)
    if settings.host not in ("127.0.0.1", "localhost") and not settings.access_token:
        print("Note: serving on the network without an access token. Set LAYGLOT_ACCESS_TOKEN or --token to require one.", file=sys.stderr)
    print(f"Layglot {__version__} on http://{settings.host}:{settings.port}  (model: {settings.model if settings.backend == 'openai' else settings.backend})", file=sys.stderr)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="warning")
    return 0


def cmd_doctor(args) -> int:
    from .pdf import ocr
    from .pdf.writer import fonts
    from .translators import make_translator

    settings = _settings(args)
    ok = True
    print(f"Layglot {__version__}")
    if ocr.available():
        langs = ocr.installed_languages()
        print(f"  OCR: Tesseract found, {len(langs)} language packs: {' '.join(langs[:20])}{' …' if len(langs) > 20 else ''}")
    else:
        print("  OCR: Tesseract not found. Scanned pages and text in pictures will be skipped.")
    from .pdf import content

    print(f"  Fast scanner (Rust): {'installed' if content.native_available() else 'not installed, using the Python version (pip install ./native for large CAD files)'}")
    regular, _ = fonts()
    print(f"  Font: {'DejaVu Sans' if regular.startswith('Layglot') else 'Helvetica (install DejaVu Sans for wider character coverage)'}")
    translator = make_translator(settings)
    print(f"  Model: {translator.describe()}")
    if settings.backend == "openai":
        t0 = time.time()
        try:
            result = translator.translate(["Guten Morgen, wie geht es Ihnen?"])[0]
            print(f"  Test translation ({time.time() - t0:.1f}s): {result}")
        except Exception as exc:
            ok = False
            print(f"  Test translation failed: {exc}")
    return 0 if ok else 1


def cmd_worker(args) -> int:
    from . import worker

    return worker.main(args.action, args.job_dir, _settings(args))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="layglot", description="Translate documents into English and keep the layout.")
    parser.add_argument("--version", action="version", version=f"layglot {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    t = sub.add_parser("translate", help="Translate a PDF")
    t.add_argument("input")
    t.add_argument("-o", "--output", help="Output file (default: <name>.en.pdf next to the input)")
    t.add_argument("--pages", help="Pages to translate, e.g. 1-3,7")
    t.add_argument("--dual", action="store_true", help="Put each original page next to its translation")
    t.add_argument("--server", help="Use a Layglot server on the network instead of translating here, e.g. http://10.0.0.5:8000")
    t.add_argument("--token", help="Access token for --server (env LAYGLOT_ACCESS_TOKEN)")
    t.add_argument("-q", "--quiet", action="store_true")
    _model_args(t)
    t.set_defaults(func=cmd_translate)

    s = sub.add_parser("serve", help="Start the web client and API")
    s.add_argument("--host", help="Address to listen on. Use 0.0.0.0 to serve the whole network (default 127.0.0.1)")
    s.add_argument("--port", type=int)
    s.add_argument("--data-dir", help="Where uploads and results are kept (default ~/.layglot)")
    s.add_argument("--token", help="Require this access token (env LAYGLOT_ACCESS_TOKEN)")
    s.add_argument("--workers", type=int, help="Documents translated at the same time (default 2)")
    _model_args(s)
    s.set_defaults(func=cmd_serve)

    d = sub.add_parser("doctor", help="Check OCR, fonts and the model connection")
    _model_args(d)
    d.set_defaults(func=cmd_doctor)

    # Used by the Rust server (layglot-server) to run the engine; not meant to be typed.
    w = sub.add_parser("worker", help="Engine process started by layglot-server (internal)")
    w.add_argument("action", choices=["info", "prepare", "run"])
    w.add_argument("job_dir", nargs="?")
    w.set_defaults(func=cmd_worker)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if args.command == "translate" and not args.token:
        import os
        args.token = os.environ.get("LAYGLOT_ACCESS_TOKEN")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
