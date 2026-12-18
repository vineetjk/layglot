"""Edit pages in place: take out chosen text operators, and add the translated layer.

Neither step re-parses the whole page through pypdf: content streams are scanned by
content.py (or its Rust twin) and edited as bytes, and the translated text is added
as a Form XObject called at the end of the page, inside its own q/Q.
"""

from __future__ import annotations

import itertools
import zlib
from dataclasses import dataclass, field
from typing import Callable, Iterator

from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    StreamObject,
)

from . import content
from .content import Matrix, ScanResult, TextOp

_names = itertools.count(1)


@dataclass
class Node:
    """One content stream (the page, or a Form XObject as it is called from its parent)."""

    data: bytes
    resources: object  # pypdf dictionary (resolved) or None
    ctm: Matrix
    scan: ScanResult
    form: object = None  # the pypdf Form XObject, None for the page itself
    children: dict[int, "Node"] = field(default_factory=dict)  # index into scan.xobjects -> node


def page_bytes(page) -> bytes:
    contents = page.get("/Contents")
    if contents is None:
        return b""
    obj = contents.get_object()
    if isinstance(obj, ArrayObject) or isinstance(obj, list):
        return b"\n".join(part.get_object().get_data() for part in obj)
    return obj.get_data()


def analyse(page, paths: bool = True, max_depth: int = 8) -> Node:
    resources = page.get("/Resources")
    resources = resources.get_object() if resources is not None else None
    data = page_bytes(page)
    root = Node(data, resources, content.IDENTITY, content.scan(data, content.font_infos(resources), content.IDENTITY, paths))
    _children(root, paths, max_depth, {})
    return root


def _children(node: Node, paths: bool, depth: int, fonts_cache: dict) -> None:
    if depth <= 0 or not node.scan.xobjects or node.resources is None:
        return
    xobjects = node.resources.get("/XObject")
    if xobjects is None:
        return
    xobjects = xobjects.get_object()
    for k, call in enumerate(node.scan.xobjects):
        ref = xobjects.get("/" + call.name)
        if ref is None:
            continue
        form = ref.get_object()
        if form.get("/Subtype") != "/Form":
            continue
        res = form.get("/Resources")
        res = res.get_object() if res is not None else node.resources
        matrix = form.get("/Matrix")
        m = tuple(float(v) for v in matrix) if matrix is not None else content.IDENTITY
        ctm = content.mul(m, call.ctm)  # type: ignore[arg-type]
        try:
            data = form.get_data()
        except Exception:  # pragma: no cover - broken stream
            continue
        key = id(res)
        if key not in fonts_cache:
            fonts_cache[key] = content.font_infos(res)
        child = Node(data, res, ctm, content.scan(data, fonts_cache[key], ctm, paths), form=form)
        node.children[k] = child
        _children(child, paths, depth - 1, fonts_cache)


def walk(node: Node) -> Iterator[Node]:
    yield node
    for child in node.children.values():
        yield from walk(child)


def text_ops(node: Node) -> Iterator[tuple[Node, int, TextOp]]:
    for n in walk(node):
        for i, op in enumerate(n.scan.texts):
            yield n, i, op


def segments(node: Node) -> list[tuple[float, float, float, float]]:
    out: list = []
    for n in walk(node):
        out.extend(n.scan.segments)
    return out


def remove_text(page, writer, root: Node, remove: Callable[[Node, int, TextOp], bool]) -> int:
    """Take out the text operators for which remove() is true. Returns how many were removed."""
    copies: dict = {}
    counter = [0]
    new = _rewrite(root, writer, remove, copies, counter)
    if new is not None:
        set_page_content(page, writer, new)
    return counter[0]


def _rewrite(node: Node, writer, remove, copies: dict, counter: list) -> bytes | None:
    edits: list[tuple[int, int, bytes]] = []
    for i, op in enumerate(node.scan.texts):
        if op.glyphs and remove(node, i, op):
            edits.append((op.start, op.end, op.replacement))
            counter[0] += 1
    xobjects = None
    for k, child in node.children.items():
        new = _rewrite(child, writer, remove, copies, counter)
        if new is None:
            continue
        key = (id(child.form), new)
        if key not in copies:
            copy = DecodedStreamObject()
            for name, value in child.form.items():
                if name not in ("/Length", "/Filter", "/DecodeParms"):
                    copy[NameObject(name)] = value
            copy.set_data(new)
            copy = _compress(copy)
            ref = writer._add_object(copy)
            name = f"LgF{next(_names)}"
            if xobjects is None:
                xobjects = _xobject_dict(node, writer)
            xobjects[NameObject("/" + name)] = ref
            copies[key] = name
        call = node.scan.xobjects[k]
        edits.append((call.name_start, call.name_end, b"/" + copies[key].encode()))
    if not edits:
        return None
    return content.rewrite(node.data, edits)


def _xobject_dict(node: Node, writer):
    res = node.resources
    x = res.get("/XObject")
    if x is None:
        x = DictionaryObject()
        res[NameObject("/XObject")] = x
        return x
    return x.get_object()


def _compress(stream: DecodedStreamObject) -> StreamObject:
    try:
        return stream.flate_encode()
    except Exception:  # pragma: no cover
        return stream


def set_page_content(page, writer, data: bytes) -> None:
    s = DecodedStreamObject()
    s.set_data(data)
    page[NameObject("/Contents")] = writer._add_object(_compress(s))


def ensure_resources(page) -> DictionaryObject:
    res = page.get("/Resources")
    if res is None:
        res = DictionaryObject()
        page[NameObject("/Resources")] = res
        return res
    return res.get_object()


def append_form(page, writer, form_ref, matrix: Matrix = content.IDENTITY) -> None:
    """Draw a Form XObject over the page, isolated from whatever state the page leaves behind."""
    res = ensure_resources(page)
    x = res.get("/XObject")
    if x is None:
        x = DictionaryObject()
        res[NameObject("/XObject")] = x
    x = x.get_object()
    name = f"LgOv{next(_names)}"
    x[NameObject("/" + name)] = form_ref
    contents = page.get("/Contents")
    parts = []
    if contents is not None:
        obj = contents.get_object()
        parts = list(obj) if isinstance(obj, (ArrayObject, list)) else [contents]
    head = DecodedStreamObject()
    head.set_data(b"q\n")
    tail = DecodedStreamObject()
    m = " ".join(content._fmt(v).decode() for v in matrix)
    tail.set_data(f"\nQ\nq {m} cm /{name} Do Q\n".encode())
    page[NameObject("/Contents")] = ArrayObject([writer._add_object(head), *parts, writer._add_object(tail)])


def form_from_page(overlay_page, writer) -> object:
    """Turn a page (from ReportLab) into a Form XObject in writer. Shared resources are copied once."""
    data = page_bytes(overlay_page)
    form = DecodedStreamObject()
    form[NameObject("/Type")] = NameObject("/XObject")
    form[NameObject("/Subtype")] = NameObject("/Form")
    mb = overlay_page.mediabox
    form[NameObject("/BBox")] = ArrayObject([NumberObject(int(v)) if float(v).is_integer() else v for v in (mb.left, mb.bottom, mb.right, mb.top)])
    res = overlay_page.get("/Resources")
    if res is not None:
        form[NameObject("/Resources")] = res.get_object().clone(writer)
    form.set_data(data)
    return writer._add_object(_compress(form))


def zlib_ok() -> bool:  # pragma: no cover - sanity helper for doctor
    return bool(zlib.compress(b"x"))
