"""HTTP API and web client. Start with `layglot serve`."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import Settings
from .jobs import JobManager
from .pdf import ocr
from .translators import make_translator

WEB = Path(__file__).parent / "web"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    translator = make_translator(settings)
    manager = JobManager(settings, translator)
    app = FastAPI(title="Layglot", version=__version__, docs_url="/api/docs", redoc_url=None)
    app.state.settings = settings
    app.state.manager = manager

    @app.middleware("http")
    async def check_token(request: Request, call_next):
        token = settings.access_token
        path = request.url.path
        if token and path.startswith("/api/") and path not in ("/api/health", "/api/info"):
            given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            given = given or request.query_params.get("token", "")
            if not hmac.compare_digest(given, token):
                return JSONResponse({"detail": "Access token required"}, status_code=401)
        return await call_next(request)

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/info")
    def info():
        return {
            "name": "Layglot",
            "version": __version__,
            "target_lang": settings.target_lang,
            "target_name": settings.target_name,
            "backend": settings.backend,
            "model": settings.model if settings.backend == "openai" else settings.backend,
            "ocr": ocr.available() and settings.ocr != "off",
            "token_required": bool(settings.access_token),
            "max_upload_mb": settings.max_upload_mb,
        }

    @app.post("/api/jobs")
    async def create_job(file: UploadFile = File(...)):
        name = Path(file.filename or "document.pdf").name
        limit = settings.max_upload_mb * 1024 * 1024
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=manager.root)
        size = 0
        with os.fdopen(fd, "wb") as fh:
            head = b""
            while chunk := await file.read(1024 * 1024):
                if not head:
                    head = chunk[:5]
                size += len(chunk)
                if size > limit:
                    fh.close()
                    os.unlink(tmp)
                    raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB")
                fh.write(chunk)
        if head != b"%PDF-":
            os.unlink(tmp)
            raise HTTPException(415, "Only PDF files are supported in this version")
        try:
            job = await asyncio.to_thread(manager.create, name, Path(tmp))
        except Exception as exc:
            raise HTTPException(422, f"Could not open this PDF: {exc}") from exc
        return job.summary()

    def _job(job_id: str):
        job = manager.get(job_id)
        if not job:
            raise HTTPException(404, "No such job")
        return job

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        return _job(job_id).summary()

    @app.delete("/api/jobs/{job_id}")
    def cancel_job(job_id: str):
        job = _job(job_id)
        job.cancel = True
        return job.summary()

    @app.get("/api/jobs/{job_id}/events")
    async def events(job_id: str, request: Request):
        job = _job(job_id)

        async def stream():
            seq = 0
            while True:
                pending = job.events[seq:]
                for event in pending:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                seq += len(pending)
                if pending and pending[-1]["type"] in ("done", "error", "cancelled"):
                    return
                if await request.is_disconnected():
                    return

                def wait():
                    with job.cond:
                        if len(job.events) <= seq:
                            job.cond.wait(timeout=15)

                await asyncio.to_thread(wait)
                if len(job.events) <= seq:
                    yield ": keep-alive\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/jobs/{job_id}/pages/{page}/{kind}.png")
    def page_image(job_id: str, page: int, kind: str):
        if kind not in ("original", "translated"):
            raise HTTPException(404)
        path = _job(job_id).previews / f"{kind}-{page}.png"
        if not path.exists():
            raise HTTPException(404, "Not ready yet")
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/jobs/{job_id}/result.pdf")
    def result(job_id: str):
        job = _job(job_id)
        if job.status != "done" or not job.result.exists():
            raise HTTPException(409, "Translation is not finished")
        stem = Path(job.filename).stem
        return FileResponse(job.result, media_type="application/pdf", filename=f"{stem}.{settings.target_lang}.pdf")

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
