"""In-process job queue for the server: one folder per job, events kept for replay."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings
from .pipeline import Cancelled, render_previews, translate_pdf
from .translators import Translator

log = logging.getLogger(__name__)


@dataclass
class Job:
    id: str
    filename: str
    folder: Path
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued | running | done | failed | cancelled
    pages: int = 0
    error: str | None = None
    events: list[dict] = field(default_factory=list)
    cancel: bool = False
    cond: threading.Condition = field(default_factory=threading.Condition)

    @property
    def source(self) -> Path:
        return self.folder / "source.pdf"

    @property
    def result(self) -> Path:
        return self.folder / "translated.pdf"

    @property
    def previews(self) -> Path:
        return self.folder / "pages"

    def add_event(self, event: dict) -> None:
        with self.cond:
            event = {"seq": len(self.events), **event}
            self.events.append(event)
            self.cond.notify_all()

    def summary(self) -> dict:
        return {
            "id": self.id, "filename": self.filename, "status": self.status, "pages": self.pages,
            "error": self.error, "created": self.created,
            "pages_done": sum(1 for e in self.events if e["type"] == "page_done"),
        }


class JobManager:
    def __init__(self, settings: Settings, translator: Translator):
        self.settings = settings
        self.translator = translator
        self.root = Path(settings.data_dir) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=max(1, settings.workers), thread_name_prefix="layglot")

    def create(self, filename: str, data_path: Path) -> Job:
        job_id = uuid.uuid4().hex[:16]
        folder = self.root / job_id
        folder.mkdir(parents=True)
        job = Job(id=job_id, filename=filename, folder=folder)
        shutil.move(str(data_path), job.source)
        job.pages = render_previews(job.source, job.previews)  # originals show at once
        job.add_event({"type": "queued", "pages": job.pages, "filename": filename})
        with self.lock:
            self.jobs[job_id] = job
        self.pool.submit(self._run, job)
        self.cleanup()
        return job

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(job_id)

    def _run(self, job: Job) -> None:
        if job.cancel:
            job.status = "cancelled"
            job.add_event({"type": "cancelled"})
            return
        job.status = "running"
        try:
            def on_event(event: dict) -> None:
                if event["type"] == "done":  # the result is written; let clients download it at once
                    job.status = "done"
                job.add_event(event)

            translate_pdf(
                job.source, job.result, self.settings, self.translator,
                on_event=on_event, preview_dir=job.previews, should_cancel=lambda: job.cancel,
            )
            job.status = "done"
        except Cancelled:
            job.status = "cancelled"
            job.add_event({"type": "cancelled"})
        except Exception as exc:
            log.exception("Job %s failed", job.id)
            job.status = "failed"
            job.error = str(exc)
            job.add_event({"type": "error", "message": str(exc)})
        (job.folder / "events.json").write_text(json.dumps(job.events, ensure_ascii=False))

    def cleanup(self) -> None:
        cutoff = time.time() - self.settings.job_ttl_hours * 3600
        with self.lock:
            old = [j for j in self.jobs.values() if j.created < cutoff and j.status in ("done", "failed", "cancelled")]
            for job in old:
                self.jobs.pop(job.id, None)
                shutil.rmtree(job.folder, ignore_errors=True)
