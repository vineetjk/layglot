import threading
from pathlib import Path

import pypdfium2
import pytest
from fastapi.testclient import TestClient

from layglot.config import Settings
from layglot.pdf.layout import Word, group_words
from layglot.pipeline import parse_pages, translate_pdf
from layglot.translators import _parse_items, make_translator, needs_translation

HERE = Path(__file__).parent


@pytest.fixture(scope="session")
def sample(tmp_path_factory) -> Path:
    import make_sample

    path = tmp_path_factory.mktemp("sample") / "sample.pdf"
    make_sample.build(path)
    return path


@pytest.fixture(scope="session")
def model_server():
    import fake_model_server

    server = fake_model_server.serve(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()


def test_parse_pages():
    assert parse_pages("1-3,5", 10) == [0, 1, 2, 4]
    assert parse_pages(None, 3) == [0, 1, 2]
    assert parse_pages("8-", 9) == [7, 8]


def test_parse_model_output():
    assert _parse_items('{"t": ["a", "b"]}', 2) == ["a", "b"]
    assert _parse_items('<think>hmm</think>```json\n["a"]\n```', 1) == ["a"]
    assert _parse_items("Hello", 1) == ["Hello"]


def test_needs_translation():
    assert not needs_translation("380 – 480 V")
    assert not needs_translation("2024-05-01")
    assert needs_translation("Schutzart")


def test_grouping_columns_and_paragraphs():
    words = [
        Word(10, 10, 40, 20, "Erste", 10), Word(42, 10, 70, 20, "Zeile", 10),
        Word(10, 22, 40, 32, "zweite", 10), Word(42, 22, 70, 32, "Zeile", 10),
        Word(200, 10, 240, 20, "Spalte", 10),
    ]
    blocks = group_words(words)
    texts = sorted(b.text for b in blocks)
    assert texts == ["Erste Zeile zweite Zeile", "Spalte"]


def test_translate_pdf_end_to_end(sample, model_server, tmp_path):
    settings = Settings(api_base=model_server, model="stand-in")
    events = []
    out = tmp_path / "out.pdf"
    stats = translate_pdf(sample, out, settings, make_translator(settings), on_event=events.append, preview_dir=tmp_path / "prev")
    assert stats["translated_pages"] == 3
    pdf = pypdfium2.PdfDocument(str(out))
    p1, p2, p3 = (" ".join(pdf[i].get_textpage().get_text_range().split()) for i in range(3))
    assert "Operating instructions for the frequency inverter" in p1
    assert "Bedienungsanleitung" not in p1  # original text layer is gone
    assert "Input voltage" in p1 and "380 – 480 V" in p1
    assert "Caution: hot surface" in p1  # text inside a picture
    assert "Press the power button" in p2
    assert "Delivery note No. 4711" in p3  # scanned page
    assert (tmp_path / "prev" / "translated-3.png").exists()
    kinds = [e["type"] for e in events]
    assert kinds[0] == "start" and kinds[-1] == "done" and kinds.count("page_done") == 3


def test_server_flow(sample, model_server, tmp_path):
    from layglot.server import create_app

    settings = Settings(api_base=model_server, model="stand-in", data_dir=tmp_path, access_token="t0ken")
    client = TestClient(create_app(settings))
    assert client.get("/api/info").json()["target_lang"] == "en"
    assert client.post("/api/jobs", files={"file": ("a.pdf", b"%PDF-1.4")}).status_code == 401
    auth = {"Authorization": "Bearer t0ken"}
    bad = client.post("/api/jobs", headers=auth, files={"file": ("a.txt", b"hello")})
    assert bad.status_code == 415
    job = client.post("/api/jobs", headers=auth, files={"file": ("sample.pdf", sample.read_bytes(), "application/pdf")}).json()
    with client.stream("GET", f"/api/jobs/{job['id']}/events?token=t0ken") as stream:
        lines = [l for l in stream.iter_lines() if l.startswith("data:")]
    assert '"type": "done"' in lines[-1]
    assert client.get(f"/api/jobs/{job['id']}/pages/1/translated.png", headers=auth).status_code == 200
    result = client.get(f"/api/jobs/{job['id']}/result.pdf", headers=auth)
    assert result.status_code == 200 and result.content.startswith(b"%PDF")
