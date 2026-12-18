"""Small helpers about scripts and spacing."""

from __future__ import annotations

import re

# Han ideographs, CJK punctuation, kana, hangul, and full-width forms
_CJK = re.compile(
    "[\u2e80-\u2fdf\u3000-\u303f\u3040-\u30ff\u3100-\u312f\u31a0-\u31bf\u31f0-\u31ff"
    "\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef]"
)
_HAN = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def is_cjk(ch: str) -> bool:
    return bool(ch) and bool(_CJK.match(ch))


def has_han(text: str) -> bool:
    return bool(_HAN.search(text or ""))


def han_count(text: str) -> int:
    return len(_HAN.findall(text or ""))


def join(left: str, right: str) -> str:
    """Join two pieces of a line: no space between CJK characters, a space otherwise."""
    if not left:
        return right
    if not right:
        return left
    if is_cjk(left[-1]) and is_cjk(right[0]):
        return left + right
    return left + " " + right


def non_latin(text: str) -> bool:
    """True if the text has letters from a script other than Latin (Han, Cyrillic, Arabic, kana, ...)."""
    return any(ch.isalpha() and ord(ch) > 0x2AF for ch in text or "")
