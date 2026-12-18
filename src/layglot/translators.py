"""Translation backends.

The main backend talks to any OpenAI-compatible chat endpoint (Ollama, vLLM,
llama.cpp server, LM Studio, LiteLLM, or a hosted API). Texts are sent in
batches as a JSON array so a page costs a few requests, not one per line.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from typing import Callable, Sequence

from .config import Settings

ProgressFn = Callable[[int, int], None]


class TranslationError(RuntimeError):
    pass


class Translator:
    name = "base"

    def __init__(self, settings: Settings):
        self.settings = settings
        self._cache: dict[str, str] = {}
        self._lock = threading.Lock()

    def translate(self, texts: Sequence[str], progress: ProgressFn | None = None) -> list[str]:
        """Translate texts, keeping order. Items that need no translation pass through."""
        out: list[str | None] = [None] * len(texts)
        todo: list[int] = []
        for i, text in enumerate(texts):
            if not needs_translation(text):
                out[i] = text
                continue
            with self._lock:
                cached = self._cache.get(text)
            if cached is not None:
                out[i] = cached
            else:
                todo.append(i)

        done = len(texts) - len(todo)
        if progress:
            progress(done, len(texts))
        for batch in _batches(todo, texts, self.settings.batch_chars):
            results = self._translate_batch([texts[i] for i in batch])
            for i, result in zip(batch, results):
                result = result.strip() or texts[i]
                out[i] = result
                with self._lock:
                    self._cache[texts[i]] = result
            done += len(batch)
            if progress:
                progress(done, len(texts))
        return [t if t is not None else "" for t in out]

    def _translate_batch(self, texts: list[str]) -> list[str]:  # pragma: no cover - abstract
        raise NotImplementedError

    def describe(self) -> str:
        return self.name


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
- Keep line breaks only where they separate list items."""


class OpenAITranslator(Translator):
    name = "openai"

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

    def _request(self, texts: list[str]) -> list[str]:
        s = self.settings
        payload = {
            "model": s.model,
            "temperature": s.temperature,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT.format(target=s.target_name)},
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


def make_translator(settings: Settings) -> Translator:
    backends = {"openai": OpenAITranslator, "echo": EchoTranslator}
    try:
        return backends[settings.backend](settings)
    except KeyError:
        raise ValueError(f"Unknown backend '{settings.backend}'. Choose one of: {', '.join(backends)}") from None
