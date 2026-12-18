"""Translation backends.

The main backend talks to any OpenAI-compatible chat endpoint (Ollama, vLLM,
llama.cpp server, LM Studio, LiteLLM, or a hosted API). Texts are sent in
batches as a JSON array so a page costs a few requests, not one per line.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Sequence

from .config import Settings

ProgressFn = Callable[[int, int], None]


class TranslationError(RuntimeError):
    pass


class Translator:
    name = "base"

    def __init__(self, settings: Settings, cache: "Cache | None" = None):
        self.settings = settings
        self._cache: dict[str, str] = {}
        self._lock = threading.Lock()
        self.disk = cache
        self.context = ""  # "drawing" adds the rules for labels in technical drawings
        self.hints: dict[str, str] = {}  # glossary terms to prefer, sent with each request
        self.requests = 0

    def cache_scope(self) -> str:
        return f"{self.name}|{self.settings.target_lang}|{PROMPT_VERSION}"

    def translate(self, texts: Sequence[str], progress: ProgressFn | None = None) -> list[str]:
        """Translate texts, keeping order. Items that need no translation pass through."""
        out: list[str | None] = [None] * len(texts)
        todo: list[int] = []
        seen: dict[str, int] = {}
        scope = self.cache_scope() + "|" + self.context
        for i, text in enumerate(texts):
            if not needs_translation(text):
                out[i] = text
                continue
            with self._lock:
                cached = self._cache.get(text)
            if cached is None and self.disk is not None:
                cached = self.disk.get(scope, text)
                if cached is not None:
                    with self._lock:
                        self._cache[text] = cached
            if cached is not None:
                out[i] = cached
            elif text in seen:
                continue  # filled in from the first copy below
            else:
                seen[text] = i
                todo.append(i)

        total = len(texts)
        done = [total - len(todo)]
        if progress:
            progress(min(done[0], total), total)
        batches = list(_batches(todo, texts, self.settings.batch_chars))

        def run(batch: list[int]) -> None:
            results = self._translate_batch([texts[i] for i in batch])
            for i, result in zip(batch, results):
                result = result.strip() or texts[i]
                out[i] = result
                with self._lock:
                    self._cache[texts[i]] = result
                if self.disk is not None:
                    self.disk.put(scope, texts[i], result)
            with self._lock:
                done[0] += len(batch)
                if progress:
                    progress(min(done[0], total), total)

        workers = max(1, min(self.settings.concurrency, len(batches)))
        if workers == 1:
            for batch in batches:
                run(batch)
        else:
            with ThreadPoolExecutor(workers) as pool:
                for f in [pool.submit(run, b) for b in batches]:
                    f.result()
        for i, text in enumerate(texts):
            if out[i] is None:
                out[i] = self._cache.get(text, text)
        return [t if t is not None else "" for t in out]

    def shorten(self, items: Sequence[tuple[str, int]]) -> list[str]:
        """Shorter wordings for texts that do not fit their place. items: (text, max characters)."""
        out = []
        for text, budget in items:
            out.append(text)
        return out

    def _translate_batch(self, texts: list[str]) -> list[str]:  # pragma: no cover - abstract
        raise NotImplementedError

    def describe(self) -> str:
        return self.name


PROMPT_VERSION = "2"


class EchoTranslator(Translator):
    """Returns the input unchanged. For testing layout and OCR without a model."""

    name = "echo"

    def _translate_batch(self, texts: list[str]) -> list[str]:
        return list(texts)


SYSTEM_PROMPT = """You translate text extracted from documents into {target}.
You receive a JSON array of strings. Each string is one block of text from a page (a paragraph, heading, table cell, label or text from an image), in any language. Some may already be in {target}.
Rules:
- Return only a JSON object of the form {{"t": [...]}} with exactly one translated string per input string, in the same order.
- Translate faithfully and naturally. Do not add notes, explanations or quotes.
- Keep numbers, units, dates, codes, part numbers, URLs, e-mail addresses and product or company names as they are.
- If a string is already in {target}, or is not language at all, return it unchanged.
- Keep line breaks only where they separate list items.
- Markers like {{{{1}}}}, {{{{2}}}} stand for codes (part numbers, designators, signals, units). Keep every marker exactly once, where it belongs in the translation.{context}{hints}"""

DRAWING_RULES = """
These strings are labels from a technical drawing (an electrical schematic, wiring diagram, terminal plan, parts list or title block):
- Translate each label on its own, tersely, as an engineer would label a drawing: use the standard term (circuit breaker, contactor, terminal block, shielded cable, emergency stop), no articles and no full sentences unless the source is a sentence.
- Keep the source's capitalisation style for headings in capitals; otherwise capitalise only the first word.
- If a string already contains its {target} wording next to the source text, return just the {target} wording."""

SHORTEN_PROMPT = """You shorten {target} labels from a technical drawing so they fit a small space.
You receive a JSON array of objects {{"text": ..., "max": N}}. For each one, return a wording of at most N characters with the same meaning, using standard abbreviations from electrical drawings (CB for circuit breaker, Term. for terminal, Ctrl for control, Pwr for power, Temp. for temperature, No. for number, Qty for quantity) and dropping words that add nothing. Keep every marker like {{{{1}}}} and every code exactly.
Return only a JSON object {{"t": [...]}} with one string per input, in order."""


class OpenAITranslator(Translator):
    name = "openai"

    def cache_scope(self) -> str:
        return f"{self.settings.model}|{self.settings.target_lang}|{PROMPT_VERSION}"

    def describe(self) -> str:
        return f"{self.settings.model} at {self.settings.api_base}"

    def _translate_batch(self, texts: list[str]) -> list[str]:
        try:
            result = self._request(texts)
            if len(result) == len(texts):
                return result
        except TranslationError:
            if len(texts) == 1:
                raise
        # The model returned the wrong number of items or bad JSON: go one by one.
        return [self._request([t])[0] for t in texts]

    def _system_prompt(self, texts: list[str]) -> str:
        target = self.settings.target_name
        context = DRAWING_RULES.format(target=target) if self.context == "drawing" else ""
        hints = ""
        used = {k: v for k, v in self.hints.items() if any(k in t for t in texts)}
        if used:
            pairs = "; ".join(f"{k} = {v}" for k, v in list(used.items())[:40])
            hints = f"\nPreferred terms: {pairs}"
        return SYSTEM_PROMPT.format(target=target, context=context, hints=hints)

    def shorten(self, items: Sequence[tuple[str, int]]) -> list[str]:
        if not items:
            return []
        payload_items = [{"text": t, "max": int(n)} for t, n in items]
        payload = {
            "model": self.settings.model,
            "temperature": self.settings.temperature,
            "messages": [
                {"role": "system", "content": SHORTEN_PROMPT.format(target=self.settings.target_name)},
                {"role": "user", "content": json.dumps(payload_items, ensure_ascii=False)},
            ],
        }
        payload.update(self.settings.extra_body or {})
        try:
            data = self._post(payload)
            content = data["choices"][0]["message"]["content"] or ""
            result = _parse_items(content, len(items))
        except Exception:  # a failed shortening is not fatal: the text is made smaller instead
            return [t for t, _ in items]
        if len(result) != len(items):
            return [t for t, _ in items]
        return [r.strip() or t for r, (t, _) in zip(result, items)]

    def _request(self, texts: list[str]) -> list[str]:
        s = self.settings
        self.requests += 1
        payload = {
            "model": s.model,
            "temperature": s.temperature,
            "messages": [
                {"role": "system", "content": self._system_prompt(texts)},
                {"role": "user", "content": json.dumps(texts, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        }
        payload.update(s.extra_body or {})
        try:
            data = self._post(payload)
        except TranslationError as exc:
            # Some servers reject response_format; retry without it.
            if "response_format" in str(exc) or "400" in str(exc):
                payload.pop("response_format", None)
                data = self._post(payload)
            else:
                raise
        try:
            content = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise TranslationError(f"Unexpected response from model server: {str(data)[:300]}") from exc
        return _parse_items(content, len(texts))

    def _post(self, payload: dict) -> dict:
        s = self.settings
        url = s.api_base.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if s.api_key:
            headers["Authorization"] = f"Bearer {s.api_key}"
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=s.request_timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:500]
            raise TranslationError(f"Model server returned {exc.code}: {body}") from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise TranslationError(f"Could not reach the model server at {url}: {exc}") from exc


def _parse_items(content: str, expected: int) -> list[str]:
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", content, flags=re.S)
    if fenced:
        content = fenced.group(1).strip()
    start = min([i for i in (content.find("{"), content.find("[")) if i >= 0], default=-1)
    if start < 0:
        if expected == 1 and content:
            return [content]
        raise TranslationError("Model did not return JSON")
    try:
        parsed, _ = json.JSONDecoder().raw_decode(content[start:])
    except json.JSONDecodeError as exc:
        if expected == 1:
            return [content]
        raise TranslationError(f"Model returned invalid JSON: {exc}") from exc
    if isinstance(parsed, dict):
        parsed = parsed.get("t") or parsed.get("translations") or next(
            (v for v in parsed.values() if isinstance(v, list)), []
        )
    if not isinstance(parsed, list):
        raise TranslationError("Model returned JSON without a list")
    return [x if isinstance(x, str) else str(x) for x in parsed]


_WORDLIKE = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def needs_translation(text: str) -> bool:
    """Skip blocks that are only numbers, symbols or single letters."""
    return bool(_WORDLIKE.search(text or ""))


def _batches(indices: list[int], texts: Sequence[str], max_chars: int):
    batch: list[int] = []
    size = 0
    for i in indices:
        n = len(texts[i])
        if batch and (size + n > max_chars or len(batch) >= 40):
            yield batch
            batch, size = [], 0
        batch.append(i)
        size += n
    if batch:
        yield batch


class Cache:
    """Translations kept on disk, so a label seen on page 3 of last week's drawing costs nothing today."""

    def __init__(self, path: str | Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Several worker processes (the Rust server runs one per document) can share this file.
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("CREATE TABLE IF NOT EXISTS t (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        self._lock = threading.Lock()

    @staticmethod
    def _key(scope: str, text: str) -> str:
        return hashlib.sha256(f"{scope}\x00{text}".encode()).hexdigest()

    def get(self, scope: str, text: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT v FROM t WHERE k=?", (self._key(scope, text),)).fetchone()
        return row[0] if row else None

    def put(self, scope: str, text: str, value: str) -> None:
        with self._lock:
            try:
                self._db.execute("INSERT OR REPLACE INTO t VALUES (?, ?)", (self._key(scope, text), value))
            except sqlite3.OperationalError:  # busy for too long: the translation is still used, only not kept
                pass


def make_translator(settings: Settings) -> Translator:
    backends = {"openai": OpenAITranslator, "echo": EchoTranslator}
    cache = None
    if settings.cache:
        try:
            cache = Cache(Path(settings.data_dir) / "cache.sqlite")
        except Exception:  # pragma: no cover - read-only home etc.
            cache = None
    try:
        return backends[settings.backend](settings, cache)
    except KeyError:
        raise ValueError(f"Unknown backend '{settings.backend}'. Choose one of: {', '.join(backends)}") from None
