"""Prepare text for translation and put it back together.

Part numbers, designators, net names, units and other codes are replaced by
placeholders ({{1}}, {{2}}, ...) before a label goes to the model and restored
afterwards, so they come back exactly as written. A glossary of terms is used as-is
where a label (apart from its codes) is made of known terms, and is otherwise given
to the model as the preferred wording.
"""

from __future__ import annotations

import csv
import functools
import hashlib
import io
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .text import has_han, is_cjk, join

PLACEHOLDER = re.compile(r"\{\{(\d+)\}\}")
_CHUNK = re.compile(r"(\{\{\d+\}\})")
# A run of characters that are neither CJK nor whitespace
_TOKEN = re.compile("[^\\s\u2e80-\u2fdf\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]+")
_CODE_CHARS = set("0123456789_+/=#~<>±°Ωµμ²³%")
_EDGE_PUNCT = "()[],.;:'\""


def is_code(token: str) -> bool:
    """True for things to keep exactly: QF1, AC380V, NXB-63, 2.5mm², L1, PE, U, 24VDC, X0 ..."""
    core = token.strip(_EDGE_PUNCT)
    if not core or not any(ch.isalnum() for ch in core):
        return False
    if any(ch in _CODE_CHARS for ch in core):
        return True
    if "-" in core.strip("-"):
        return True
    if core.isalpha() and core.isupper() and len(core) <= 3:
        return True
    return len(core) == 1 and core.isalpha()


@dataclass
class Masked:
    text: str  # with placeholders
    codes: list[str] = field(default_factory=list)

    def restore(self, translated: str) -> tuple[str, bool]:
        """Put the codes back. Returns (text, every placeholder was found exactly once)."""
        seen: dict[int, int] = {}

        def put(m: re.Match) -> str:
            k = int(m.group(1))
            seen[k] = seen.get(k, 0) + 1
            return self.codes[k - 1] if 1 <= k <= len(self.codes) else ""

        out = PLACEHOLDER.sub(put, translated)
        ok = all(seen.get(k, 0) == 1 for k in range(1, len(self.codes) + 1))
        if not ok:
            missing = [c for k, c in enumerate(self.codes, 1) if not seen.get(k)]
            for c in missing:
                if c in out:
                    continue  # the model wrote the code itself instead of its placeholder
                out = join(out.rstrip(), c)
        return re.sub(r"[ \t]{2,}", " ", out).strip(), ok


def mask(text: str) -> Masked:
    codes: list[str] = []

    def sub(m: re.Match) -> str:
        token = m.group(0)
        if not is_code(token):
            return token
        # Keep the punctuation around a code outside the placeholder: "(QF1)" -> "({{1}})"
        lead = len(token) - len(token.lstrip("(["))
        trail = len(token) - len(token.rstrip(")],.;:"))
        core = token[lead : len(token) - trail if trail else None]
        codes.append(core)
        return token[:lead] + "{{%d}}" % len(codes) + (token[len(token) - trail :] if trail else "")

    return Masked(_TOKEN.sub(sub, text), codes)


class Glossary:
    def __init__(self, entries: dict[str, str] | None = None):
        self.entries: dict[str, str] = dict(entries or {})
        self._sorted: list[str] | None = None

    def __len__(self) -> int:
        return len(self.entries)

    def update(self, other: "Glossary") -> None:
        self.entries.update(other.entries)
        self._sorted = None

    @property
    def fingerprint(self) -> str:
        h = hashlib.sha256()
        for k in sorted(self.entries):
            h.update(f"{k}\t{self.entries[k]}\n".encode())
        return h.hexdigest()[:16]

    @classmethod
    def parse(cls, data: str) -> "Glossary":
        entries = {}
        dialect = "excel-tab" if "\t" in data.split("\n", 3)[0] or data.count("\t") > data.count(",") else "excel"
        for row in csv.reader(io.StringIO(data), dialect=dialect):
            if not row or row[0].lstrip().startswith("#") or len(row) < 2:
                continue
            src, dst = row[0].strip(), row[1].strip()
            if src and dst:
                entries[src] = dst
        return cls(entries)

    @classmethod
    def load(cls, spec: str | None) -> "Glossary":
        """spec: comma-separated list of files and built-in names ("electrical"), or "none"."""
        g = cls()
        for part in (spec or "").split(","):
            part = part.strip()
            if not part or part == "none":
                continue
            path = Path(part).expanduser()
            if path.exists():
                g.update(cls.parse(path.read_text(encoding="utf-8-sig")))
            else:
                g.update(builtin(part))
        return g

    def direct(self, masked: str) -> str | None:
        """Translate a masked label from the glossary alone, if every Chinese part is a known term."""
        if not has_han(masked):
            return None
        whole = self.entries.get(masked.strip().strip("：:"))
        if whole is not None:
            return whole + (":" if masked.rstrip().endswith(("：", ":")) else "")
        chunks = [c for c in _split(masked) if c.strip()]
        pieces: list[str] = []
        for i, chunk in enumerate(chunks):
            if has_han(chunk):
                core = chunk.strip("：:，,、 ")
                hit = self.entries.get(core)
                if hit is None:
                    return None
                # A bilingual label ("主回路 MAIN CIRCUIT"): the English is already there.
                neighbours = [c for c in (chunks[i - 1] if i else "", chunks[i + 1] if i + 1 < len(chunks) else "")
                              if c and not has_han(c) and not PLACEHOLDER.search(c) and len(re.sub(r"[^A-Za-z]", "", c)) >= 4]
                if any(set(re.findall(r"[a-z]+", n.lower())) <= set(re.findall(r"[a-z]+", hit.lower())) for n in neighbours):
                    continue
                pieces.append(hit + (":" if chunk.rstrip().endswith(("：", ":")) else ""))
            else:
                pieces.append(chunk.strip())
        return _assemble(pieces)
    def hints(self, texts: list[str], limit: int = 40) -> dict[str, str]:
        """Glossary entries that occur in these texts, longest first."""
        if not self.entries:
            return {}
        if self._sorted is None:
            self._sorted = sorted(self.entries, key=len, reverse=True)
        joined = "\n".join(texts)
        out: dict[str, str] = {}
        for k in self._sorted:
            if len(k) >= 2 and k in joined:
                out[k] = self.entries[k]
                if len(out) >= limit:
                    break
        return out


def _split(masked: str) -> list[str]:
    """Split into runs of CJK text and runs of everything else (codes, Latin words)."""
    out: list[str] = []
    buf = ""
    mode = None
    for part in _CHUNK.split(masked):
        if PLACEHOLDER.fullmatch(part or ""):
            if buf:
                out.append(buf)
            out.append(part)
            buf, mode = "", None
            continue
        for ch in part:
            m = "cjk" if (is_cjk(ch) or (mode == "cjk" and ch in "：:，,、")) else ("space" if ch.isspace() else "other")
            if m == "space":
                if buf:
                    out.append(buf)
                buf, mode = "", None
                continue
            if mode is not None and m != mode:
                out.append(buf)
                buf = ""
            buf += ch
            mode = m
    if buf:
        out.append(buf)
    # Join neighbouring Latin words so "MAIN CIRCUIT" stays one piece
    merged: list[str] = []
    for p in out:
        if merged and not has_han(p) and not has_han(merged[-1]) and not PLACEHOLDER.fullmatch(p) and not PLACEHOLDER.fullmatch(merged[-1]):
            merged[-1] += " " + p
        else:
            merged.append(p)
    return merged


_NO_SPACE_AFTER = ("(", "[", "/", "-")
_NO_SPACE_BEFORE = (")", "]", ",", ".", ":", ";", "/", "-")


def _assemble(pieces: list[str]) -> str:
    out = ""
    for k, p in enumerate(pieces):
        if not out:
            out = p
            continue
        first_word = p.split(" ", 1)[0]
        if not (first_word.isupper() or PLACEHOLDER.match(p)) and p[:1].isupper() and len(first_word) > 1:
            p = p[0].lower() + p[1:]  # "Power incoming" in the middle of a label -> "power incoming"
        if out.endswith(_NO_SPACE_AFTER) or p.startswith(_NO_SPACE_BEFORE):
            out += p
        else:
            out += " " + p
    return out


@functools.lru_cache(maxsize=None)
def builtin(name: str) -> Glossary:
    names = {"electrical": "electrical-zh-en.csv"}
    file = names.get(name)
    if file is None:
        raise ValueError(f"Unknown glossary '{name}'. Built-in glossaries: {', '.join(names)}; or give a CSV file path.")
    data = resources.files("layglot.glossaries").joinpath(file).read_text(encoding="utf-8")
    return Glossary.parse(data)


# Abbreviations used on drawings, tried before asking the model for a shorter wording.
ABBREVIATIONS = [
    (r"\bcircuit breaker\b", "CB"), (r"\bemergency stop\b", "E-stop"), (r"\bterminal block\b", "TB"),
    (r"\bterminals\b", "terms"), (r"\bterminal\b", "term."), (r"\bcontrol\b", "ctrl"), (r"\bpower\b", "pwr"),
    (r"\bsupply\b", "sup."), (r"\btemperature\b", "temp."), (r"\bfrequency\b", "freq."), (r"\bnumber\b", "no."),
    (r"\bquantity\b", "qty"), (r"\bauxiliary\b", "aux."), (r"\bdistribution\b", "distr."), (r"\bcabinet\b", "cab."),
    (r"\bswitch\b", "sw."), (r"\bcontactor\b", "cont."), (r"\btransformer\b", "xfmr"), (r"\bresistor\b", "res."),
    (r"\bvoltage\b", "volt."), (r"\bcurrent\b", "curr."), (r"\bground(ing)?\b", "gnd"), (r"\bindicator\b", "ind."),
    (r"\bincoming\b", "in."), (r"\boutgoing\b", "out."), (r"\bmaximum\b", "max."), (r"\bminimum\b", "min."),
    (r"\bthe\b ", ""), (r"\band\b", "&"),
]


def abbreviate(text: str) -> str:
    out = text
    for pattern, short in ABBREVIATIONS:
        def keep_case(m: re.Match, short=short) -> str:
            word = m.group(0)
            if word.isupper() and len(word) > 1:
                return short.upper()
            if word[:1].isupper():
                return short[:1].upper() + short[1:]
            return short
        out = re.sub(pattern, keep_case, out, flags=re.I)
    return re.sub(r"\s{2,}", " ", out).strip()
