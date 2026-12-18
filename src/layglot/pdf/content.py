"""Read and edit PDF content streams without a full parse.

A content stream is tokenised once. A small interpreter follows the graphics and
text state, so for every operator that paints text we know where it lands on the
page, and for every Form XObject call we know the matrix it is drawn with. It also
collects the straight lines and rectangles of the drawing (table borders, cell
walls, wires), which tell us how much room a translated label has.

Removing text is done per operator and by position: only the operators whose
glyphs sit inside a block we translate are taken out, so English labels, part
numbers and anything else we keep stay exactly as they were. A removed operator
is replaced by an empty TJ that moves the text position by the same amount, so
text drawn after it in the same text object does not shift.

The Rust extension (layglot_native) does the same work much faster on large CAD
pages. This module is the reference version and the fallback when the extension
is not installed; both return the same results.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

import os

try:  # pragma: no cover - depends on the build
    import layglot_native as _native  # type: ignore
except ImportError:  # pragma: no cover
    _native = None
if os.environ.get("LAYGLOT_NATIVE", "").lower() in ("0", "off", "false", "no"):
    _native = None  # force the Python scanner (for comparisons and debugging)


def _install_fast_ascii85() -> None:
    """Let pypdf decode ASCII85 streams with the Rust decoder.

    Python's base64.a85decode runs a loop per byte; on drawings whose content is ASCII85
    encoded (some CAD and report tools do this) it costs more than everything else on the
    page. The Rust version gives the same bytes; anything unusual goes back to Python.
    """
    if _native is None or not hasattr(_native, "a85decode"):
        return
    try:
        import pypdf.filters as _filters
    except ImportError:  # pragma: no cover
        return
    slow = getattr(_filters, "a85decode", None)
    if slow is None or getattr(slow, "_layglot", False):
        return

    def a85decode(b, *, foldspaces=False, adobe=False, ignorechars=b" \t\n\r\v"):
        if not foldspaces and isinstance(b, (bytes, bytearray)):
            try:
                return _native.a85decode(bytes(b), adobe, bytes(ignorechars))
            except ValueError:
                pass
        return slow(b, foldspaces=foldspaces, adobe=adobe, ignorechars=ignorechars)

    a85decode._layglot = True  # type: ignore[attr-defined]
    _filters.a85decode = a85decode


_install_fast_ascii85()

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

# Font code modes
ONE_BYTE, TWO_BYTE, GBK_VARIABLE = 0, 1, 2


@dataclass
class FontInfo:
    mode: int = ONE_BYTE
    default_width: float = 500.0  # in 1/1000 text space units
    widths: dict[int, float] = field(default_factory=dict)
    vertical: bool = False

    def as_tuple(self):
        return (self.mode, self.default_width, self.widths, self.vertical)


@dataclass
class TextOp:
    start: int
    end: int
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1 in user space
    replacement: bytes
    font: str
    glyphs: int
    size: float  # effective size on the page


@dataclass
class XObjectCall:
    start: int
    end: int
    name_start: int
    name_end: int
    name: str
    ctm: Matrix


@dataclass
class ScanResult:
    texts: list[TextOp] = field(default_factory=list)
    xobjects: list[XObjectCall] = field(default_factory=list)
    segments: list[tuple[float, float, float, float]] = field(default_factory=list)


def native_available() -> bool:
    return _native is not None


def mul(a: Matrix, b: Matrix) -> Matrix:
    return (
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    )


def apply(m: Matrix, x: float, y: float) -> tuple[float, float]:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


# --- tokenizer ----------------------------------------------------------------

WS = b" \t\r\n\x0c\x00"
DELIM = b"()<>[]{}/%"
_REGULAR = re.compile(rb"[^ \t\r\n\x0c\x00()<>\[\]{}/%]+")
_NUMBER = re.compile(rb"[+-]?(\d+\.?\d*|\.\d+)$")
_ESCAPES = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}


def _literal_string(data: bytes, i: int) -> tuple[bytes, int]:
    """data[i] == '('. Returns (decoded bytes, index after the closing paren)."""
    out = bytearray()
    depth = 1
    i += 1
    n = len(data)
    while i < n:
        ch = data[i]
        if ch == 0x5C:  # backslash
            i += 1
            if i >= n:
                break
            e = data[i]
            if e in _ESCAPES:
                out.append(_ESCAPES[e])
                i += 1
            elif 0x30 <= e <= 0x37:
                j = i
                while j < n and j < i + 3 and 0x30 <= data[j] <= 0x37:
                    j += 1
                out.append(int(data[i:j], 8) & 0xFF)
                i = j
            elif e in (0x0A, 0x0D):  # line continuation
                i += 1
                if e == 0x0D and i < n and data[i] == 0x0A:
                    i += 1
            else:
                out.append(e)
                i += 1
            continue
        if ch == 0x28:
            depth += 1
        elif ch == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
        out.append(ch)
        i += 1
    return bytes(out), n


def _hex_string(data: bytes, i: int) -> tuple[bytes, int]:
    j = data.find(b">", i + 1)
    if j < 0:
        j = len(data)
    digits = re.sub(rb"[^0-9A-Fa-f]", b"", data[i + 1 : j])
    if len(digits) % 2:
        digits += b"0"
    return bytes.fromhex(digits.decode()), j + 1


def _skip_inline_image(data: bytes, i: int) -> int:
    """i points just after the ID operator. Return the index after EI."""
    n = len(data)
    if i < n and data[i] in WS:
        i += 1
    while True:
        j = data.find(b"EI", i)
        if j < 0:
            return n
        before = data[j - 1] if j > 0 else 32
        after = data[j + 2] if j + 2 < n else 32
        if before in WS and (after in WS or j + 2 >= n):
            return j + 2
        i = j + 2


# --- interpreter --------------------------------------------------------------

PAINT = {b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"}


def scan(data: bytes, fonts: dict[str, FontInfo], ctm: Matrix = IDENTITY, paths: bool = True) -> ScanResult:
    if _native is not None:
        try:
            return _from_native(_native.scan(data, {k: v.as_tuple() for k, v in fonts.items()}, tuple(ctm), paths))
        except Exception as exc:  # pragma: no cover - fall back rather than fail the page
            log.warning("Native scanner failed (%s); using the Python version", exc)
    return scan_python(data, fonts, ctm, paths)


def _from_native(raw) -> ScanResult:
    texts, xobjects, segments = raw
    return ScanResult(
        texts=[TextOp(s, e, tuple(b), bytes(r), f, g, z) for (s, e, b, r, f, g, z) in texts],
        xobjects=[XObjectCall(s, e, ns, ne, n, tuple(m)) for (s, e, ns, ne, n, m) in xobjects],
        segments=[tuple(s) for s in segments],
    )


def scan_python(data: bytes, fonts: dict[str, FontInfo], ctm: Matrix = IDENTITY, paths: bool = True) -> ScanResult:
    result = ScanResult()
    n = len(data)
    i = 0
    operands: list = []  # values
    first_start = -1  # start offset of the first pending operand
    stack: list = []  # for arrays/dicts: list of (kind, list)
    gs: list[Matrix] = []
    CTM = ctm
    Tm = Tlm = IDENTITY
    Tc = Tw = Ts = 0.0
    Th = 1.0
    TL = 0.0
    font_name = ""
    Tfs = 0.0
    font = FontInfo()
    cur = start_pt = (0.0, 0.0)
    pending: list[tuple[float, float, float, float]] = []
    name_span = (0, 0)

    def push(value, s):
        nonlocal first_start
        if stack:
            stack[-1][1].append(value)
        else:
            if not operands:
                first_start = s
            operands.append(value)

    def show(codes: bytes) -> tuple[float, float, int]:
        """Advance for a string, in text space. Returns (tx, ty, glyphs)."""
        tx = ty = 0.0
        count = 0
        j = 0
        L = len(codes)
        while j < L:
            if font.mode == TWO_BYTE:
                code = (codes[j] << 8) | (codes[j + 1] if j + 1 < L else 0)
                single = False
                j += 2
            elif font.mode == GBK_VARIABLE and codes[j] >= 0x81 and j + 1 < L:
                code = (codes[j] << 8) | codes[j + 1]
                single = False
                j += 2
            else:
                code = codes[j]
                single = True
                j += 1
            count += 1
            space = Tw if (single and code == 32) else 0.0
            if font.vertical:
                ty += -Tfs + Tc + space
            else:
                w = font.widths.get(code)
                if w is None:
                    w = font.default_width if not (font.mode == GBK_VARIABLE and single) else font.default_width / 2
                tx += (w / 1000.0 * Tfs + Tc + space) * Th
        return tx, ty, count

    def emit_text(op_start: int, op_end: int, tx: float, ty: float, glyphs: int, prefix: bytes):
        nonlocal Tm
        M = mul(Tm, CTM)
        if font.vertical:
            corners = [(-0.5 * Tfs, 0.0), (0.5 * Tfs, 0.0), (-0.5 * Tfs, ty), (0.5 * Tfs, ty)]
        else:
            lo, hi = Ts - 0.22 * Tfs, Ts + 0.88 * Tfs
            corners = [(0.0, lo), (tx, lo), (0.0, hi), (tx, hi)]
        pts = [apply(M, x, y) for x, y in corners]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        size = Tfs * math.sqrt(abs(M[0] * M[3] - M[1] * M[2])) if Tfs else 0.0
        if font.vertical:
            num = -ty * 1000.0 / Tfs if Tfs else 0.0
        else:
            num = -tx * 1000.0 / (Tfs * Th) if Tfs and Th else 0.0
        repl = prefix + (b"[%s] TJ" % _fmt(num) if num else b"")
        result.texts.append(TextOp(op_start, op_end, (min(xs), min(ys), max(xs), max(ys)), repl, font_name, glyphs, size))
        Tm = mul((1.0, 0.0, 0.0, 1.0, tx, ty), Tm)

    while i < n:
        ch = data[i]
        if ch in WS:
            i += 1
            continue
        if ch == 0x25:  # % comment
            j = data.find(b"\n", i)
            k = data.find(b"\r", i)
            ends = [x for x in (j, k) if x >= 0]
            i = min(ends) if ends else n
            continue
        s = i
        if ch == 0x28:
            value, i = _literal_string(data, i)
            push(value, s)
            continue
        if ch == 0x3C:
            if i + 1 < n and data[i + 1] == 0x3C:
                stack.append(("dict", [], s))
                i += 2
                continue
            value, i = _hex_string(data, i)
            push(value, s)
            continue
        if ch == 0x3E:
            if i + 1 < n and data[i + 1] == 0x3E:
                i += 2
                if stack:
                    _, items, s0 = stack.pop()
                    push(("dict", items), s0)
                continue
            i += 1
            continue
        if ch == 0x5B:
            stack.append(("array", [], s))
            i += 1
            continue
        if ch == 0x5D:
            i += 1
            if stack:
                _, items, s0 = stack.pop()
                push(items, s0)
            continue
        if ch == 0x2F:  # name
            m = _REGULAR.match(data, i + 1)
            end = m.end() if m else i + 1
            push(("name", data[i + 1 : end].decode("latin-1"), s, end), s)
            i = end
            continue
        if ch in b"{}":
            i += 1
            continue
        m = _REGULAR.match(data, i)
        if not m:
            i += 1
            continue
        tok = m.group()
        i = m.end()
        if _NUMBER.match(tok):
            push(float(tok), s)
            continue
        if tok in (b"true", b"false", b"null"):
            push(tok, s)
            continue
        if stack:  # stray operator inside an array: ignore
            continue

        op = tok
        ops = operands
        op_start = first_start if ops else s
        op_end = i
        operands = []
        first_start = -1

        def num(k: int, default: float = 0.0) -> float:
            try:
                v = ops[k]
                return float(v) if isinstance(v, (int, float)) else default
            except IndexError:
                return default

        if op == b"q":
            gs.append(CTM)
        elif op == b"Q":
            if gs:
                CTM = gs.pop()
        elif op == b"cm" and len(ops) >= 6:
            CTM = mul(tuple(num(k) for k in range(6)), CTM)  # type: ignore[arg-type]
        elif op == b"BT":
            Tm = Tlm = IDENTITY
        elif op == b"Tf" and len(ops) >= 2:
            nm = ops[0]
            font_name = nm[1] if isinstance(nm, tuple) and nm[0] == "name" else ""
            Tfs = num(1)
            font = fonts.get(font_name) or FontInfo()
        elif op == b"Tc":
            Tc = num(0)
        elif op == b"Tw":
            Tw = num(0)
        elif op == b"Tz":
            Th = num(0, 100.0) / 100.0
        elif op == b"TL":
            TL = num(0)
        elif op == b"Ts":
            Ts = num(0)
        elif op == b"Td":
            Tlm = mul((1.0, 0.0, 0.0, 1.0, num(0), num(1)), Tlm)
            Tm = Tlm
        elif op == b"TD":
            TL = -num(1)
            Tlm = mul((1.0, 0.0, 0.0, 1.0, num(0), num(1)), Tlm)
            Tm = Tlm
        elif op == b"Tm" and len(ops) >= 6:
            Tlm = Tm = tuple(num(k) for k in range(6))  # type: ignore[assignment]
        elif op == b"T*":
            Tlm = mul((1.0, 0.0, 0.0, 1.0, 0.0, -TL), Tlm)
            Tm = Tlm
        elif op in (b"Tj", b"'", b'"'):
            prefix = b""
            if op == b"'" or op == b'"':
                if op == b'"' and len(ops) >= 3:
                    Tw, Tc = num(0), num(1)
                    prefix = b"%s Tw %s Tc " % (_fmt(Tw), _fmt(Tc))
                Tlm = mul((1.0, 0.0, 0.0, 1.0, 0.0, -TL), Tlm)
                Tm = Tlm
                prefix += b"T* "
            string = ops[-1] if ops and isinstance(ops[-1], bytes) else b""
            tx, ty, g = show(string)
            emit_text(op_start, op_end, tx, ty, g, prefix)
        elif op == b"TJ":
            arr = ops[0] if ops and isinstance(ops[0], list) else []
            tx = ty = 0.0
            g = 0
            for item in arr:
                if isinstance(item, bytes):
                    a, b, c = show(item)
                    tx += a
                    ty += b
                    g += c
                elif isinstance(item, (int, float)):
                    if font.vertical:
                        ty -= item / 1000.0 * Tfs
                    else:
                        tx -= item / 1000.0 * Tfs * Th
            emit_text(op_start, op_end, tx, ty, g, b"")
        elif op == b"Do" and ops:
            nm = ops[0]
            if isinstance(nm, tuple) and nm[0] == "name":
                result.xobjects.append(XObjectCall(op_start, op_end, nm[2], nm[3], nm[1], CTM))
        elif op == b"ID":
            i = _skip_inline_image(data, i)
        elif paths:
            if op == b"m" and len(ops) >= 2:
                cur = start_pt = apply(CTM, num(0), num(1))
            elif op == b"l" and len(ops) >= 2:
                p = apply(CTM, num(0), num(1))
                pending.append((cur[0], cur[1], p[0], p[1]))
                cur = p
            elif op in (b"c", b"v", b"y") and len(ops) >= 4:
                cur = apply(CTM, num(len(ops) - 2), num(len(ops) - 1))
            elif op == b"h":
                pending.append((cur[0], cur[1], start_pt[0], start_pt[1]))
                cur = start_pt
            elif op == b"re" and len(ops) >= 4:
                x, y, w, h = num(0), num(1), num(2), num(3)
                p = [apply(CTM, x, y), apply(CTM, x + w, y), apply(CTM, x + w, y + h), apply(CTM, x, y + h)]
                for k in range(4):
                    a, b = p[k], p[(k + 1) % 4]
                    pending.append((a[0], a[1], b[0], b[1]))
                cur = start_pt = p[0]
            elif op in PAINT:
                _commit(pending, result.segments)
                pending = []
            elif op == b"n":
                pending = []
    return result


def _commit(pending, out) -> None:
    for x0, y0, x1, y1 in pending:
        if abs(x1 - x0) < 0.5 and abs(y1 - y0) >= 1.5:
            out.append((x0, min(y0, y1), x0, max(y0, y1)))
        elif abs(y1 - y0) < 0.5 and abs(x1 - x0) >= 1.5:
            out.append((min(x0, x1), y0, max(x0, x1), y0))


def _fmt(v: float) -> bytes:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return (s if s not in ("-0", "") else "0").encode()


def rewrite(data: bytes, edits: list[tuple[int, int, bytes]]) -> bytes:
    """Replace byte ranges. edits: (start, end, replacement), non-overlapping."""
    if not edits:
        return data
    out = bytearray()
    pos = 0
    for s, e, r in sorted(edits):
        if s < pos:
            continue
        out += data[pos:s]
        out += b" " + r + b" " if r else b" "
        pos = e
    out += data[pos:]
    return bytes(out)


# --- fonts --------------------------------------------------------------------


def font_infos(resources) -> dict[str, FontInfo]:
    """FontInfo for every font in a pypdf resources dictionary."""
    out: dict[str, FontInfo] = {}
    if not resources:
        return out
    try:
        fonts = resources.get_object().get("/Font")
        if not fonts:
            return out
        for key, ref in fonts.get_object().items():
            try:
                out[str(key)[1:]] = _font_info(ref.get_object())
            except Exception as exc:  # pragma: no cover - odd fonts
                log.debug("font %s: %s", key, exc)
                out[str(key)[1:]] = FontInfo()
    except Exception:  # pragma: no cover
        pass
    return out


_STD = {"Helvetica": "Helvetica", "Arial": "Helvetica", "Times": "Times-Roman", "Courier": "Courier"}


def _font_info(f) -> FontInfo:
    subtype = f.get("/Subtype")
    if subtype == "/Type0":
        enc = f.get("/Encoding")
        enc_name = str(enc) if not hasattr(enc, "get_object") or isinstance(enc.get_object(), str) else ""
        try:
            enc_obj = enc.get_object() if enc is not None else None
            if hasattr(enc_obj, "get") and enc_obj.get("/CMapName"):
                enc_name = str(enc_obj.get("/CMapName"))
            elif enc_obj is not None and not hasattr(enc_obj, "get"):
                enc_name = str(enc_obj)
        except Exception:
            pass
        mode = TWO_BYTE
        upper = enc_name.upper()
        if any(k in upper for k in ("GBK-EUC", "GB-EUC", "GBPC", "GBK2K", "GBKP", "B5PC", "ETEN", "HKSCS", "KSC-EUC", "EUC")):
            mode = GBK_VARIABLE
        vertical = upper.endswith("-V")
        desc = f.get("/DescendantFonts")
        dw, widths = 1000.0, {}
        if desc:
            d = desc.get_object()[0].get_object()
            dw = float(d.get("/DW", 1000))
            if "IDENTITY" in upper and d.get("/W") is not None:
                widths = _cid_widths(d.get("/W").get_object())
        return FontInfo(mode=mode, default_width=dw, widths=widths, vertical=vertical)

    widths: dict[int, float] = {}
    scale = 1.0
    if subtype == "/Type3":
        fm = f.get("/FontMatrix")
        if fm:
            scale = float(fm[0]) * 1000.0
    first = int(f.get("/FirstChar", 0) or 0)
    w = f.get("/Widths")
    if w is not None:
        for k, v in enumerate(w.get_object()):
            widths[first + k] = float(v) * scale
    else:
        base = str(f.get("/BaseFont", "")).lstrip("/")
        widths = _standard_widths(base)
    avg = (sum(widths.values()) / len(widths)) if widths else 500.0
    missing = 0.0
    desc = f.get("/FontDescriptor")
    if desc is not None:
        missing = float(desc.get_object().get("/MissingWidth", 0) or 0)
    return FontInfo(mode=ONE_BYTE, default_width=missing or avg, widths=widths)


def _cid_widths(w) -> dict[int, float]:
    out: dict[int, float] = {}
    i = 0
    items = list(w)
    while i < len(items):
        first = int(items[i])
        nxt = items[i + 1].get_object() if hasattr(items[i + 1], "get_object") else items[i + 1]
        if isinstance(nxt, (list, tuple)) or hasattr(nxt, "__iter__") and not isinstance(nxt, (int, float, str)):
            for k, v in enumerate(nxt):
                out[first + k] = float(v)
            i += 2
        else:
            last = int(nxt)
            v = float(items[i + 2])
            if last - first < 70000:
                for c in range(first, last + 1):
                    out[c] = v
            i += 3
    return out


def _standard_widths(base: str) -> dict[int, float]:
    from reportlab.pdfbase import pdfmetrics

    name = base.split("+")[-1]
    std = None
    for prefix, rl in _STD.items():
        if name.startswith(prefix):
            std = rl
            if "Bold" in name and rl == "Helvetica":
                std = "Helvetica-Bold"
            break
    if std is None:
        return {}
    try:
        widths = pdfmetrics.getFont(std).widths
        return {i: float(w) for i, w in enumerate(widths)}
    except Exception:  # pragma: no cover
        return {}
