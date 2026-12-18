//! Fast scanner for PDF content streams, used by Layglot.
//!
//! This is a line-for-line port of `layglot.pdf.content.scan_python`: it tokenises a
//! content stream once, follows the graphics and text state, and reports
//!
//! * every text-showing operator with its byte range, its box on the page and the empty
//!   `TJ` that replaces it when its text is removed,
//! * every `Do` call with the matrix it is drawn with,
//! * the straight horizontal and vertical lines that are painted (table rules, wires).
//!
//! Large CAD exports have content streams of tens of megabytes; this is the part of the
//! pipeline that is pure byte crunching, so it is done here. Results must equal the
//! Python version exactly (the test suite compares them).

use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::collections::HashMap;

type Matrix = [f64; 6];
const IDENTITY: Matrix = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0];

const ONE_BYTE: i64 = 0;
const TWO_BYTE: i64 = 1;
const GBK_VARIABLE: i64 = 2;

#[derive(Clone)]
struct Font {
    mode: i64,
    default_width: f64,
    widths: HashMap<i64, f64>,
    vertical: bool,
}

impl Default for Font {
    fn default() -> Self {
        Font { mode: ONE_BYTE, default_width: 500.0, widths: HashMap::new(), vertical: false }
    }
}

#[derive(Clone, Debug)]
enum Value {
    Num(f64),
    Str(Vec<u8>),
    Name { name: String, start: usize, end: usize },
    Array(Vec<Value>),
    Dict,
}

fn mul(a: &Matrix, b: &Matrix) -> Matrix {
    [
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    ]
}

fn apply(m: &Matrix, x: f64, y: f64) -> (f64, f64) {
    (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])
}

#[inline]
fn is_ws(c: u8) -> bool {
    matches!(c, b' ' | b'\t' | b'\r' | b'\n' | 0x0c | 0x00)
}

#[inline]
fn is_regular(c: u8) -> bool {
    !is_ws(c) && !matches!(c, b'(' | b')' | b'<' | b'>' | b'[' | b']' | b'{' | b'}' | b'/' | b'%')
}

fn find(data: &[u8], needle: &[u8], from: usize) -> Option<usize> {
    if from >= data.len() || needle.is_empty() {
        return None;
    }
    data[from..].windows(needle.len()).position(|w| w == needle).map(|p| p + from)
}

fn literal_string(data: &[u8], mut i: usize) -> (Vec<u8>, usize) {
    let n = data.len();
    let mut out = Vec::new();
    let mut depth = 1;
    i += 1;
    while i < n {
        let ch = data[i];
        if ch == b'\\' {
            i += 1;
            if i >= n {
                break;
            }
            let e = data[i];
            match e {
                b'n' => { out.push(10); i += 1; }
                b'r' => { out.push(13); i += 1; }
                b't' => { out.push(9); i += 1; }
                b'b' => { out.push(8); i += 1; }
                b'f' => { out.push(12); i += 1; }
                b'0'..=b'7' => {
                    let mut j = i;
                    let mut v: u32 = 0;
                    while j < n && j < i + 3 && (b'0'..=b'7').contains(&data[j]) {
                        v = v * 8 + (data[j] - b'0') as u32;
                        j += 1;
                    }
                    out.push((v & 0xFF) as u8);
                    i = j;
                }
                b'\n' | b'\r' => {
                    i += 1;
                    if e == b'\r' && i < n && data[i] == b'\n' {
                        i += 1;
                    }
                }
                _ => { out.push(e); i += 1; }
            }
            continue;
        }
        if ch == b'(' {
            depth += 1;
        } else if ch == b')' {
            depth -= 1;
            if depth == 0 {
                return (out, i + 1);
            }
        }
        out.push(ch);
        i += 1;
    }
    (out, n)
}

fn hex_string(data: &[u8], i: usize) -> (Vec<u8>, usize) {
    let j = find(data, b">", i + 1).unwrap_or(data.len());
    let mut digits: Vec<u8> = data[(i + 1).min(j)..j].iter().copied().filter(|c| c.is_ascii_hexdigit()).collect();
    if digits.len() % 2 == 1 {
        digits.push(b'0');
    }
    let val = |c: u8| -> u8 {
        match c {
            b'0'..=b'9' => c - b'0',
            b'a'..=b'f' => c - b'a' + 10,
            _ => c - b'A' + 10,
        }
    };
    let out = digits.chunks(2).map(|p| val(p[0]) * 16 + val(p[1])).collect();
    (out, j + 1)
}

fn skip_inline_image(data: &[u8], mut i: usize) -> usize {
    let n = data.len();
    if i < n && is_ws(data[i]) {
        i += 1;
    }
    loop {
        let j = match find(data, b"EI", i) {
            Some(j) => j,
            None => return n,
        };
        let before = if j > 0 { data[j - 1] } else { 32 };
        let after = if j + 2 < n { data[j + 2] } else { 32 };
        if is_ws(before) && (is_ws(after) || j + 2 >= n) {
            return j + 2;
        }
        i = j + 2;
    }
}

fn is_number(tok: &[u8]) -> bool {
    // [+-]?(\d+\.?\d*|\.\d+)$
    let mut k = 0;
    if k < tok.len() && (tok[k] == b'+' || tok[k] == b'-') {
        k += 1;
    }
    let rest = &tok[k..];
    if rest.is_empty() {
        return false;
    }
    if rest[0].is_ascii_digit() {
        let mut p = 0;
        while p < rest.len() && rest[p].is_ascii_digit() {
            p += 1;
        }
        if p < rest.len() && rest[p] == b'.' {
            p += 1;
        }
        while p < rest.len() && rest[p].is_ascii_digit() {
            p += 1;
        }
        p == rest.len()
    } else if rest[0] == b'.' {
        rest.len() > 1 && rest[1..].iter().all(|c| c.is_ascii_digit())
    } else {
        false
    }
}

fn parse_number(tok: &[u8]) -> f64 {
    let s = std::str::from_utf8(tok).unwrap_or("0");
    let s = s.strip_prefix('+').unwrap_or(s);
    let s = if s.ends_with('.') { &s[..s.len() - 1] } else { s };
    let s = if s.starts_with("-.") {
        format!("-0{}", &s[1..])
    } else if s.starts_with('.') {
        format!("0{}", s)
    } else {
        s.to_string()
    };
    s.parse::<f64>().unwrap_or(0.0)
}

/// Same as Python's f"{v:.3f}".rstrip("0").rstrip(".") with "-0" turned into "0".
fn fmt(v: f64) -> String {
    let mut s = format!("{:.3}", v);
    while s.ends_with('0') {
        s.pop();
    }
    while s.ends_with('.') {
        s.pop();
    }
    if s == "-0" || s.is_empty() {
        "0".to_string()
    } else {
        s
    }
}

struct TextOp {
    start: usize,
    end: usize,
    bbox: (f64, f64, f64, f64),
    replacement: Vec<u8>,
    font: String,
    glyphs: usize,
    size: f64,
}

struct XObj {
    start: usize,
    end: usize,
    name_start: usize,
    name_end: usize,
    name: String,
    ctm: Matrix,
}

#[derive(Default)]
struct Scan {
    texts: Vec<TextOp>,
    xobjects: Vec<XObj>,
    segments: Vec<(f64, f64, f64, f64)>,
}

fn commit(pending: &[(f64, f64, f64, f64)], out: &mut Vec<(f64, f64, f64, f64)>) {
    for &(x0, y0, x1, y1) in pending {
        if (x1 - x0).abs() < 0.5 && (y1 - y0).abs() >= 1.5 {
            out.push((x0, y0.min(y1), x0, y0.max(y1)));
        } else if (y1 - y0).abs() < 0.5 && (x1 - x0).abs() >= 1.5 {
            out.push((x0.min(x1), y0, x0.max(x1), y0));
        }
    }
}

struct State<'a> {
    fonts: &'a HashMap<String, Font>,
    ctm: Matrix,
    tm: Matrix,
    tlm: Matrix,
    tc: f64,
    tw: f64,
    ts: f64,
    th: f64,
    tl: f64,
    font_name: String,
    tfs: f64,
    font: Font,
}

impl<'a> State<'a> {
    fn show(&self, codes: &[u8]) -> (f64, f64, usize) {
        let (mut tx, mut ty) = (0.0f64, 0.0f64);
        let mut count = 0;
        let l = codes.len();
        let mut j = 0;
        let f = &self.font;
        while j < l {
            let code: i64;
            let single: bool;
            if f.mode == TWO_BYTE {
                code = ((codes[j] as i64) << 8) | (if j + 1 < l { codes[j + 1] as i64 } else { 0 });
                single = false;
                j += 2;
            } else if f.mode == GBK_VARIABLE && codes[j] >= 0x81 && j + 1 < l {
                code = ((codes[j] as i64) << 8) | codes[j + 1] as i64;
                single = false;
                j += 2;
            } else {
                code = codes[j] as i64;
                single = true;
                j += 1;
            }
            count += 1;
            let space = if single && code == 32 { self.tw } else { 0.0 };
            if f.vertical {
                ty += -self.tfs + self.tc + space;
            } else {
                let w = match f.widths.get(&code) {
                    Some(w) => *w,
                    None => {
                        if !(f.mode == GBK_VARIABLE && single) {
                            f.default_width
                        } else {
                            f.default_width / 2.0
                        }
                    }
                };
                tx += (w / 1000.0 * self.tfs + self.tc + space) * self.th;
            }
        }
        (tx, ty, count)
    }

    fn emit(&mut self, out: &mut Scan, start: usize, end: usize, tx: f64, ty: f64, glyphs: usize, prefix: Vec<u8>) {
        let m = mul(&self.tm, &self.ctm);
        let tfs = self.tfs;
        let corners: [(f64, f64); 4] = if self.font.vertical {
            [(-0.5 * tfs, 0.0), (0.5 * tfs, 0.0), (-0.5 * tfs, ty), (0.5 * tfs, ty)]
        } else {
            let lo = self.ts - 0.22 * tfs;
            let hi = self.ts + 0.88 * tfs;
            [(0.0, lo), (tx, lo), (0.0, hi), (tx, hi)]
        };
        let pts: Vec<(f64, f64)> = corners.iter().map(|&(x, y)| apply(&m, x, y)).collect();
        let fold = |f: fn(f64, f64) -> f64, k: usize| -> f64 {
            let v: Vec<f64> = pts.iter().map(|p| if k == 0 { p.0 } else { p.1 }).collect();
            v[1..].iter().fold(v[0], |a, &b| f(a, b))
        };
        // Python's min()/max() keep the first of equal values; for floats that only differs
        // for -0.0 vs 0.0, which compare equal and print the same.
        let x0 = fold(|a, b| if b < a { b } else { a }, 0);
        let y0 = fold(|a, b| if b < a { b } else { a }, 1);
        let x1 = fold(|a, b| if b > a { b } else { a }, 0);
        let y1 = fold(|a, b| if b > a { b } else { a }, 1);
        let size = if tfs != 0.0 { tfs * (m[0] * m[3] - m[1] * m[2]).abs().sqrt() } else { 0.0 };
        let num = if self.font.vertical {
            if tfs != 0.0 { -ty * 1000.0 / tfs } else { 0.0 }
        } else if tfs != 0.0 && self.th != 0.0 {
            -tx * 1000.0 / (tfs * self.th)
        } else {
            0.0
        };
        let mut repl = prefix;
        if num != 0.0 {
            repl.extend_from_slice(format!("[{}] TJ", fmt(num)).as_bytes());
        }
        out.texts.push(TextOp {
            start,
            end,
            bbox: (x0, y0, x1, y1),
            replacement: repl,
            font: self.font_name.clone(),
            glyphs,
            size,
        });
        self.tm = mul(&[1.0, 0.0, 0.0, 1.0, tx, ty], &self.tm);
    }
}

fn num_at(ops: &[Value], k: usize, default: f64) -> f64 {
    match ops.get(k) {
        Some(Value::Num(v)) => *v,
        _ => default,
    }
}

fn scan_impl(data: &[u8], fonts: &HashMap<String, Font>, ctm: Matrix, paths: bool) -> Scan {
    let mut result = Scan::default();
    let n = data.len();
    let mut i = 0usize;
    let mut operands: Vec<Value> = Vec::new();
    let mut first_start: usize = 0;
    let mut stack: Vec<(bool, Vec<Value>, usize)> = Vec::new(); // (is_dict, items, start)
    let mut gs: Vec<Matrix> = Vec::new();
    let mut st = State {
        fonts,
        ctm,
        tm: IDENTITY,
        tlm: IDENTITY,
        tc: 0.0,
        tw: 0.0,
        ts: 0.0,
        th: 1.0,
        tl: 0.0,
        font_name: String::new(),
        tfs: 0.0,
        font: Font::default(),
    };
    let mut cur = (0.0f64, 0.0f64);
    let mut start_pt = (0.0f64, 0.0f64);
    let mut pending: Vec<(f64, f64, f64, f64)> = Vec::new();

    macro_rules! push {
        ($v:expr, $s:expr) => {{
            let v = $v;
            if let Some(top) = stack.last_mut() {
                top.1.push(v);
            } else {
                if operands.is_empty() {
                    first_start = $s;
                }
                operands.push(v);
            }
        }};
    }

    while i < n {
        let ch = data[i];
        if is_ws(ch) {
            i += 1;
            continue;
        }
        if ch == b'%' {
            let j = find(data, b"\n", i);
            let k = find(data, b"\r", i);
            i = match (j, k) {
                (Some(a), Some(b)) => a.min(b),
                (Some(a), None) => a,
                (None, Some(b)) => b,
                (None, None) => n,
            };
            continue;
        }
        let s = i;
        if ch == b'(' {
            let (v, ni) = literal_string(data, i);
            i = ni;
            push!(Value::Str(v), s);
            continue;
        }
        if ch == b'<' {
            if i + 1 < n && data[i + 1] == b'<' {
                stack.push((true, Vec::new(), s));
                i += 2;
                continue;
            }
            let (v, ni) = hex_string(data, i);
            i = ni;
            push!(Value::Str(v), s);
            continue;
        }
        if ch == b'>' {
            if i + 1 < n && data[i + 1] == b'>' {
                i += 2;
                if let Some((_, _items, s0)) = stack.pop() {
                    push!(Value::Dict, s0);
                }
                continue;
            }
            i += 1;
            continue;
        }
        if ch == b'[' {
            stack.push((false, Vec::new(), s));
            i += 1;
            continue;
        }
        if ch == b']' {
            i += 1;
            if let Some((_, items, s0)) = stack.pop() {
                push!(Value::Array(items), s0);
            }
            continue;
        }
        if ch == b'/' {
            let mut end = i + 1;
            while end < n && is_regular(data[end]) {
                end += 1;
            }
            let name: String = data[i + 1..end].iter().map(|&b| b as char).collect();
            push!(Value::Name { name, start: s, end }, s);
            i = end;
            continue;
        }
        if ch == b'{' || ch == b'}' {
            i += 1;
            continue;
        }
        let mut end = i;
        while end < n && is_regular(data[end]) {
            end += 1;
        }
        if end == i {
            i += 1;
            continue;
        }
        let tok = &data[i..end];
        i = end;
        if is_number(tok) {
            push!(Value::Num(parse_number(tok)), s);
            continue;
        }
        if tok == b"true" || tok == b"false" || tok == b"null" {
            push!(Value::Str(tok.to_vec()), s);
            continue;
        }
        if !stack.is_empty() {
            continue; // stray operator inside an array
        }

        let ops = std::mem::take(&mut operands);
        let op_start = if ops.is_empty() { s } else { first_start };
        let op_end = i;
        let num = |k: usize| num_at(&ops, k, 0.0);

        match tok {
            b"q" => gs.push(st.ctm),
            b"Q" => {
                if let Some(m) = gs.pop() {
                    st.ctm = m;
                }
            }
            b"cm" if ops.len() >= 6 => {
                let m = [num(0), num(1), num(2), num(3), num(4), num(5)];
                st.ctm = mul(&m, &st.ctm);
            }
            b"BT" => {
                st.tm = IDENTITY;
                st.tlm = IDENTITY;
            }
            b"Tf" if ops.len() >= 2 => {
                st.font_name = match &ops[0] {
                    Value::Name { name, .. } => name.clone(),
                    _ => String::new(),
                };
                st.tfs = num(1);
                st.font = st.fonts.get(&st.font_name).cloned().unwrap_or_default();
            }
            b"Tc" => st.tc = num(0),
            b"Tw" => st.tw = num(0),
            b"Tz" => st.th = num_at(&ops, 0, 100.0) / 100.0,
            b"TL" => st.tl = num(0),
            b"Ts" => st.ts = num(0),
            b"Td" => {
                st.tlm = mul(&[1.0, 0.0, 0.0, 1.0, num(0), num(1)], &st.tlm);
                st.tm = st.tlm;
            }
            b"TD" => {
                st.tl = -num(1);
                st.tlm = mul(&[1.0, 0.0, 0.0, 1.0, num(0), num(1)], &st.tlm);
                st.tm = st.tlm;
            }
            b"Tm" if ops.len() >= 6 => {
                st.tlm = [num(0), num(1), num(2), num(3), num(4), num(5)];
                st.tm = st.tlm;
            }
            b"T*" => {
                st.tlm = mul(&[1.0, 0.0, 0.0, 1.0, 0.0, -st.tl], &st.tlm);
                st.tm = st.tlm;
            }
            b"Tj" | b"'" | b"\"" => {
                let mut prefix: Vec<u8> = Vec::new();
                if tok == b"'" || tok == b"\"" {
                    if tok == b"\"" && ops.len() >= 3 {
                        st.tw = num(0);
                        st.tc = num(1);
                        prefix.extend_from_slice(format!("{} Tw {} Tc ", fmt(st.tw), fmt(st.tc)).as_bytes());
                    }
                    st.tlm = mul(&[1.0, 0.0, 0.0, 1.0, 0.0, -st.tl], &st.tlm);
                    st.tm = st.tlm;
                    prefix.extend_from_slice(b"T* ");
                }
                let string: &[u8] = match ops.last() {
                    Some(Value::Str(b)) => b,
                    _ => b"",
                };
                let (tx, ty, g) = st.show(string);
                st.emit(&mut result, op_start, op_end, tx, ty, g, prefix);
            }
            b"TJ" => {
                let empty = Vec::new();
                let arr = match ops.first() {
                    Some(Value::Array(a)) => a,
                    _ => &empty,
                };
                let (mut tx, mut ty, mut g) = (0.0f64, 0.0f64, 0usize);
                for item in arr {
                    match item {
                        Value::Str(b) => {
                            let (a, bb, c) = st.show(b);
                            tx += a;
                            ty += bb;
                            g += c;
                        }
                        Value::Num(v) => {
                            if st.font.vertical {
                                ty -= v / 1000.0 * st.tfs;
                            } else {
                                tx -= v / 1000.0 * st.tfs * st.th;
                            }
                        }
                        _ => {}
                    }
                }
                st.emit(&mut result, op_start, op_end, tx, ty, g, Vec::new());
            }
            b"Do" if !ops.is_empty() => {
                if let Value::Name { name, start, end } = &ops[0] {
                    result.xobjects.push(XObj {
                        start: op_start,
                        end: op_end,
                        name_start: *start,
                        name_end: *end,
                        name: name.clone(),
                        ctm: st.ctm,
                    });
                }
            }
            b"ID" => {
                i = skip_inline_image(data, i);
            }
            _ if paths => match tok {
                b"m" if ops.len() >= 2 => {
                    cur = apply(&st.ctm, num(0), num(1));
                    start_pt = cur;
                }
                b"l" if ops.len() >= 2 => {
                    let p = apply(&st.ctm, num(0), num(1));
                    pending.push((cur.0, cur.1, p.0, p.1));
                    cur = p;
                }
                b"c" | b"v" | b"y" if ops.len() >= 4 => {
                    let k = ops.len();
                    cur = apply(&st.ctm, num(k - 2), num(k - 1));
                }
                b"h" => {
                    pending.push((cur.0, cur.1, start_pt.0, start_pt.1));
                    cur = start_pt;
                }
                b"re" if ops.len() >= 4 => {
                    let (x, y, w, h) = (num(0), num(1), num(2), num(3));
                    let p = [
                        apply(&st.ctm, x, y),
                        apply(&st.ctm, x + w, y),
                        apply(&st.ctm, x + w, y + h),
                        apply(&st.ctm, x, y + h),
                    ];
                    for k in 0..4 {
                        let (a, b) = (p[k], p[(k + 1) % 4]);
                        pending.push((a.0, a.1, b.0, b.1));
                    }
                    cur = p[0];
                    start_pt = p[0];
                }
                b"S" | b"s" | b"f" | b"F" | b"f*" | b"B" | b"B*" | b"b" | b"b*" => {
                    commit(&pending, &mut result.segments);
                    pending.clear();
                }
                b"n" => pending.clear(),
                _ => {}
            },
            _ => {}
        }
    }
    result
}

type FontTuple = (i64, f64, HashMap<i64, f64>, bool);
type TextTuple<'py> = (usize, usize, (f64, f64, f64, f64), Bound<'py, PyBytes>, String, usize, f64);
type XTuple = (usize, usize, usize, usize, String, (f64, f64, f64, f64, f64, f64));

/// scan(data, fonts, ctm, paths) -> (texts, xobjects, segments)
#[pyfunction]
#[pyo3(signature = (data, fonts, ctm=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0), paths=true))]
fn scan<'py>(
    py: Python<'py>,
    data: &[u8],
    fonts: HashMap<String, FontTuple>,
    ctm: (f64, f64, f64, f64, f64, f64),
    paths: bool,
) -> (Vec<TextTuple<'py>>, Vec<XTuple>, Vec<(f64, f64, f64, f64)>) {
    let fonts: HashMap<String, Font> = fonts
        .into_iter()
        .map(|(k, (mode, default_width, widths, vertical))| (k, Font { mode, default_width, widths, vertical }))
        .collect();
    let m = [ctm.0, ctm.1, ctm.2, ctm.3, ctm.4, ctm.5];
    let r = py.allow_threads(|| scan_impl(data, &fonts, m, paths));
    let texts = r
        .texts
        .into_iter()
        .map(|t| (t.start, t.end, t.bbox, PyBytes::new(py, &t.replacement), t.font, t.glyphs, t.size))
        .collect();
    let xobjects = r
        .xobjects
        .into_iter()
        .map(|x| (x.start, x.end, x.name_start, x.name_end, x.name, (x.ctm[0], x.ctm[1], x.ctm[2], x.ctm[3], x.ctm[4], x.ctm[5])))
        .collect();
    (texts, xobjects, r.segments)
}


/// Same result as Python's base64.a85decode(data, adobe=adobe, ignorechars=ignorechars).
/// Raises ValueError on anything unusual; the caller then uses Python's own decoder, so
/// error messages and edge cases stay exactly Python's.
#[pyfunction]
#[pyo3(signature = (data, adobe=false, ignorechars=b" \t\n\r\x0b".as_slice()))]
fn a85decode<'py>(py: Python<'py>, data: &[u8], adobe: bool, ignorechars: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let mut b = data;
    if adobe {
        if !b.ends_with(b"~>") {
            return Err(pyo3::exceptions::PyValueError::new_err("missing end marker"));
        }
        b = if b.starts_with(b"<~") && b.len() >= 4 { &b[2..b.len() - 2] } else { &b[..b.len() - 2] };
    }
    let mut ignore = [false; 256];
    for &c in ignorechars {
        ignore[c as usize] = true;
    }
    let out = py.allow_threads(|| -> Result<Vec<u8>, &'static str> {
        let mut out = Vec::with_capacity(b.len() / 5 * 4 + 4);
        let mut curr = [0u8; 5];
        let mut k = 0usize;
        for &x in b.iter().chain(b"uuuu".iter()) {
            if (b'!'..=b'u').contains(&x) {
                curr[k] = x;
                k += 1;
                if k == 5 {
                    let mut acc: u64 = 0;
                    for &c in &curr {
                        acc = 85 * acc + (c - 33) as u64;
                    }
                    if acc > u32::MAX as u64 {
                        return Err("overflow");
                    }
                    out.extend_from_slice(&(acc as u32).to_be_bytes());
                    k = 0;
                }
            } else if x == b'z' {
                if k != 0 {
                    return Err("z inside tuple");
                }
                out.extend_from_slice(&[0, 0, 0, 0]);
            } else if ignore[x as usize] {
                continue;
            } else {
                return Err("bad digit");
            }
        }
        let padding = 4 - k;
        if padding > 0 {
            let keep = out.len().saturating_sub(padding);
            out.truncate(keep);
        }
        Ok(out)
    });
    match out {
        Ok(v) => Ok(PyBytes::new(py, &v)),
        Err(e) => Err(pyo3::exceptions::PyValueError::new_err(e)),
    }
}

#[pymodule]
fn layglot_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(scan, m)?)?;
    m.add_function(wrap_pyfunction!(a85decode, m)?)?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}
