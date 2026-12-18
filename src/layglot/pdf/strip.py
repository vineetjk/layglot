"""Remove the text-drawing operators from a page so translated text can take its place.

Only the operators that paint glyphs (Tj, TJ, ', ") are dropped. Everything else,
including colour and state changes made inside text objects, is kept, so images,
lines, tables and backgrounds stay exactly as they were.
"""

from __future__ import annotations

from pypdf.generic import ContentStream, NameObject

SHOW_TEXT = {b"Tj", b"TJ", b"'", b'"'}


def _strip_stream(stream_obj, pdf) -> ContentStream:
    cs = ContentStream(stream_obj, pdf)
    cs.operations = [(operands, op) for operands, op in cs.operations if op not in SHOW_TEXT]
    return cs


def _strip_forms(resources, pdf, seen: set[int]) -> None:
    if not resources:
        return
    resources = resources.get_object()
    xobjects = resources.get("/XObject")
    if not xobjects:
        return
    for _, ref in xobjects.get_object().items():
        key = getattr(ref, "idnum", None)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        form = ref.get_object()
        if form.get("/Subtype") != "/Form":
            continue
        cs = _strip_stream(form, pdf)
        form.set_data(cs.get_data())
        _strip_forms(form.get("/Resources"), pdf, seen)


def strip_text(page, pdf) -> None:
    """Strip visible text from a pypdf page (in place), including text inside form XObjects."""
    contents = page.get_contents()
    if contents is not None:
        cs = _strip_stream(contents, pdf)
        page.replace_contents(cs)
    _strip_forms(page.get(NameObject("/Resources")), pdf, set())
