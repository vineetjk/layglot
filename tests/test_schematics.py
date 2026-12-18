"""Chinese electrical drawings: in-place translation, kept English, scans, and the Rust scanner."""

import random
import threading
from pathlib import Path

import pypdf
import pypdfium2
import pytest

from layglot.config import Settings
from layglot.pdf import content
from layglot.pipeline import translate_pdf
from layglot.segments import mask
from layglot.text import has_han
from layglot.translators import make_translator

HERE = Path(__file__).parent


@pytest.fixture(scope="module")
def drawings(tmp_path_factory) -> Path:
    import make_schematics

    path = tmp_path_factory.mktemp("schematics") / "schematics.pdf"
    make_schematics.build(path)
    return path


@pytest.fixture(scope="module")
def translated(drawings, tmp_path_factory):
    import fake_model_server

    server = fake_model_server.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = Settings(api_base=f"http://127.0.0.1:{server.server_address[1]}/v1", model="stand-in", cache=False)
    out = tmp_path_factory.mktemp("out") / "schematics.en.pdf"
    stats = translate_pdf(drawings, out, settings, make_translator(settings))
    server.shutdown()
    pdf = pypdfium2.PdfDocument(str(out))
    pages = [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]
    return stats, pages


def test_every_page_translated(translated):
    stats, pages = translated
    assert stats["translated_pages"] == stats["pages"] == 5
    for text in pages:
        assert not has_han(text), "Chinese left in the text layer"


def test_english_and_codes_kept_once(translated):
    _, pages = translated
    p1 = pages[0]
    # Labels that were already English, part numbers and designators are left exactly as
    # they were: present, and not duplicated by the translation.
    assert p1.count("QF1") == 1
    assert p1.count("MAIN CIRCUIT") == 1
    assert p1.count("NXB-63 3P C32") == 2  # on the drawing and in the parts list
    assert "Circuit breaker" in p1 and "Auxiliary relay" in p1 and "Parts list" in p1


def test_scanned_sheet(translated):
    _, pages = translated
    p3 = " ".join(pages[2].split())
    assert "Auxiliary relay" in p3
    assert "Notes" in p3
    # A note line read from the scan is translated as one sentence, not in pieces.
    assert "see chapter 5 of the commissioning manual" in p3


def test_text_in_pictures_and_outlines(translated):
    _, pages = translated
    p4 = " ".join(pages[3].split())
    assert "Nameplate" in p4 and "Danger" in p4
    p5 = " ".join(pages[4].split())
    assert "Lighting circuit" in p5


def test_codes_survive_masking():
    m = mask("1. 所有接地线截面积不小于2.5mm²，接线端子 XT1-3")
    assert "2.5mm²" not in m.text and "XT1-3" not in m.text
    back, ok = m.restore(m.text.replace("所有接地线截面积不小于", "earth wires at least "))
    assert ok and "2.5mm²" in back and "XT1-3" in back
    # A model that writes the code itself instead of the placeholder: not added twice.
    back, _ = m.restore("Earth wires at least 2.5mm², terminal XT1-3")
    assert back.count("2.5mm²") == 1 and back.count("XT1-3") == 1


# --- Rust scanner -------------------------------------------------------------

native = pytest.importorskip("layglot_native", reason="Rust scanner not installed (pip install ./native)")


def _streams(path):
    reader = pypdf.PdfReader(str(path))
    for page in reader.pages:
        res = page.get("/Resources")
        fonts = content.font_infos(res) if res else {}
        data = page.get_contents()
        if data is not None:
            yield data.get_data(), fonts


def _both(data, fonts, ctm=content.IDENTITY, paths=True):
    py = content.scan_python(data, fonts, ctm, paths)
    rs = content._from_native(native.scan(data, {k: v.as_tuple() for k, v in fonts.items()}, ctm, paths))
    return py, rs


def test_rust_scanner_matches_python(drawings):
    for data, fonts in _streams(drawings):
        for paths in (True, False):
            py, rs = _both(data, fonts, paths=paths)
            assert py == rs


def test_rust_scanner_matches_python_on_damaged_streams(drawings):
    F = content.FontInfo
    fonts = {
        "F1": F(content.ONE_BYTE, 500, {32: 250, 65: 600}),
        "F2": F(content.TWO_BYTE, 1000, {0x4E00: 900}),
        "F3": F(content.GBK_VARIABLE, 1000, {}),
        "F4": F(content.TWO_BYTE, 1000, {}, True),
    }
    tricky = (
        b"q 1 0 0 1 10 20 cm BT /F1 12 Tf 2 Tc 3 Tw 90 Tz 5 TL 1 Ts 10 700 Td (a \\(b\\) \\101\\n c\\\nd) Tj "
        b"[(AB) -250 (C) 120.5] TJ T* (n) ' 1 2 (q) \" ET Q BT /F2 9 Tf 1 0 0 1 50 50 Tm <4e004e01 4e0> Tj "
        b"/F3 8 Tf (\xb5\xe7a\xd4) Tj /F4 10 Tf 0 1 -1 0 300 300 Tm [<0043> -500 <0044>] TJ ET\n% note (\n"
        b"0 0 m 100 0 l 100 50 l h S 10 10 50 20 re f 3 4 v n /Fm0 Do BI /W 2 /H 2 ID \x00\xffEI\x01 EI "
        b"<< /MCID 3 /A [1 (s)] >> BDC (x) Tj EMC [ 1 { } true null ] pop .5 -.5 +3. 7 Tz (a) Tj"
    )
    bases = [tricky] + [d[:20000] for d, _ in _streams(drawings)][:2]
    rng = random.Random(7)
    alphabet = b"()<>[]{}/%\\ \n\r\t0123456789.+-TjJdmlfSqQcmBIDE'\"*abc"
    for _ in range(600):
        d = bytearray(rng.choice(bases))
        for _ in range(rng.randint(0, 10)):
            k = rng.randrange(len(d))
            r = rng.random()
            if r < 0.4:
                d[k] = rng.choice(alphabet)
            elif r < 0.7:
                d[k:k] = bytes([rng.choice(alphabet)])
            else:
                del d[k]
        py, rs = _both(bytes(d), fonts, (1, 0.1, 0, 1, 3, 4), rng.random() < 0.5)
        assert py == rs


def test_rust_ascii85_matches_python():
    import base64

    rng = random.Random(3)
    for _ in range(2000):
        raw = bytes(rng.randrange(256) if rng.random() > 0.2 else 0 for _ in range(rng.randrange(60)))
        enc = base64.a85encode(raw, adobe=True, wrapcol=rng.choice([0, 7]))
        assert native.a85decode(enc, True, b" \n\r\t\x0c\x00") == base64.a85decode(enc, adobe=True, ignorechars=b" \n\r\t\x0c\x00")
