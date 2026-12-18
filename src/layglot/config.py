"""Settings, read from environment variables (LAYGLOT_*) with CLI overrides."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

LANGUAGE_NAMES = {
    "en": "English", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "pl": "Polish", "ru": "Russian", "uk": "Ukrainian",
    "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "ar": "Arabic", "hi": "Hindi",
    "kn": "Kannada", "ta": "Tamil", "te": "Telugu", "tr": "Turkish", "vi": "Vietnamese",
}


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(f"LAYGLOT_{name}")
    return value if value not in (None, "") else default


@dataclass
class Settings:
    # Translation backend: "openai" (any OpenAI-compatible endpoint) or "echo" (testing)
    backend: str = "openai"
    api_base: str = "http://localhost:11434/v1"
    api_key: str = ""
    model: str = "qwen2.5:7b-instruct"
    temperature: float = 0.0
    request_timeout: float = 180.0
    extra_body: dict = field(default_factory=dict)  # merged into each chat request, e.g. {"chat_template_kwargs": {"enable_thinking": false}}
    batch_chars: int = 2500
    concurrency: int = 4  # translation requests sent at the same time
    cache: bool = True  # keep translations in <data_dir>/cache.sqlite

    # Glossary: "electrical" (built in), paths to CSV files (source,target), or "none"; comma separated
    glossary: str = "electrical"
    # Layout: "auto" treats pages with many drawn lines as drawings (one block per label), "drawing" or "document"
    layout: str = "auto"
    pages_per_chunk: int = 8

    # Only English is offered for now; kept as a setting so other targets can follow.
    target_lang: str = "en"
    source_lang: str = "auto"

    # OCR for scanned pages and for text inside images
    ocr: str = "auto"  # auto | off | force
    ocr_langs: str = "auto"  # "auto" picks by detected script, or e.g. "deu+fra"
    ocr_dpi: int = 300
    ocr_min_conf: int = 55
    min_image_area: float = 2500.0  # in PDF points squared; smaller images are skipped

    # Server
    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = Path.home() / ".layglot"
    access_token: str = ""
    max_upload_mb: int = 100
    workers: int = 2
    job_ttl_hours: int = 24

    @property
    def target_name(self) -> str:
        return LANGUAGE_NAMES.get(self.target_lang, self.target_lang)

    @classmethod
    def from_env(cls) -> "Settings":
        s = cls()
        updates = {}
        for f in fields(cls):
            raw = _env(f.name.upper())
            if raw is None:
                continue
            current = getattr(s, f.name)
            if isinstance(current, bool):
                updates[f.name] = raw.lower() in ("1", "true", "yes", "on")
            elif isinstance(current, int):
                updates[f.name] = int(raw)
            elif isinstance(current, float):
                updates[f.name] = float(raw)
            elif isinstance(current, dict):
                updates[f.name] = json.loads(raw)
            elif isinstance(current, Path):
                updates[f.name] = Path(raw).expanduser()
            else:
                updates[f.name] = raw
        # Common aliases so existing OpenAI-style env files work as-is
        if "api_key" not in updates and os.environ.get("OPENAI_API_KEY"):
            updates["api_key"] = os.environ["OPENAI_API_KEY"]
        if "api_base" not in updates and os.environ.get("OPENAI_BASE_URL"):
            updates["api_base"] = os.environ["OPENAI_BASE_URL"]
        return replace(s, **updates)

    def merged(self, **overrides) -> "Settings":
        return replace(self, **{k: v for k, v in overrides.items() if v is not None})
