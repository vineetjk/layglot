"""The Rust server (layglot-server) driving the engine end to end.

Skipped when the binary has not been built: `cargo build --release --manifest-path server/Cargo.toml`,
or point LAYGLOT_SERVER_BIN at it.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pypdfium2
import pytest

from layglot.cli import main as cli

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "test-token"


def _binary() -> Path | None:
    env = os.environ.get("LAYGLOT_SERVER_BIN")
    if env:
        return Path(env)
    name = "layglot-server.exe" if os.name == "nt" else "layglot-server"
    for profile in ("release", "debug"):
        path = ROOT / "server" / "target" / profile / name
        if path.exists():
            return path
    found = shutil.which("layglot-server")
    return Path(found) if found else None


BIN = _binary()
pytestmark = pytest.mark.skipif(BIN is None, reason="layglot-server is not built")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _request(url: str, data: bytes | None = None, headers: dict | None = None, method: str | None = None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def _upload(base: str, name: str, payload: bytes, token: str | None = TOKEN):
    boundary = "layglotboundary"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
        "Content-Type: application/pdf\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return _request(f"{base}/api/jobs", body, headers, "POST")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import fake_model_server

    model = fake_model_server.serve(0)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    port = _free_port()
    env = {
        **os.environ,
        "LAYGLOT_PYTHON": sys.executable,
        "LAYGLOT_API_BASE": f"http://127.0.0.1:{model.server_address[1]}/v1",
        "LAYGLOT_MODEL": "stand-in",
        "LAYGLOT_CACHE": "false",
        "LAYGLOT_ACCESS_TOKEN": TOKEN,
        "LAYGLOT_MAX_UPLOAD_MB": "5",
        "LAYGLOT_DATA_DIR": str(tmp_path_factory.mktemp("server-data")),
        "LAYGLOT_PORT": str(port),
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), os.environ.get("PYTHONPATH", "")]),
    }
    proc = subprocess.Popen([str(BIN)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(150):
        if proc.poll() is not None:
            pytest.fail("layglot-server exited: " + proc.stdout.read().decode(errors="replace"))
        try:
            if _request(f"{base}/api/health")[0] == 200:
                break
        except OSError:
            pass
        time.sleep(0.2)
    yield base
    proc.terminate()
    proc.wait(timeout=20)
    model.shutdown()


def test_health_info_and_web_client(server):
    status, body, _ = _request(f"{server}/api/health")
    assert status == 200 and json.loads(body)["server"] == "layglot-server"
    info = json.loads(_request(f"{server}/api/info")[1])
    assert info["model"] == "stand-in" and info["token_required"] is True and info["max_upload_mb"] == 5
    status, body, headers = _request(f"{server}/")
    assert status == 200 and b"Layglot" in body and headers["content-type"].startswith("text/html")
    assert _request(f"{server}/app.js")[0] == 200


def test_token_and_upload_checks(server, tmp_path):
    assert _request(f"{server}/api/jobs/nope")[0] == 401
    assert _request(f"{server}/api/jobs/nope?token=wrong")[0] == 401
    assert _request(f"{server}/api/jobs/nope?token={TOKEN}")[0] == 404
    assert _upload(server, "a.pdf", b"%PDF-1.7", token=None)[0] == 401
    status, body, _ = _upload(server, "notes.txt", b"hello, not a pdf")
    assert status == 415
    status, body, _ = _upload(server, "big.pdf", b"%PDF-" + b"0" * (6 * 1024 * 1024))
    assert status == 413 and b"5 MB" in body
    status, body, _ = _upload(server, "broken.pdf", b"%PDF-1.7 this is not really a PDF")
    assert status == 422


def test_cli_translates_through_rust_server(server, tmp_path):
    import make_sample

    src = tmp_path / "Bedienungsanleitung.pdf"
    make_sample.build(src)
    out = tmp_path / "out.pdf"
    code = cli(["translate", str(src), "-o", str(out), "--server", server, "--token", TOKEN, "-q"])
    assert code == 0 and out.exists()
    pdf = pypdfium2.PdfDocument(str(out))
    text = pdf[0].get_textpage().get_text_range()
    assert "Operating instructions for the frequency inverter" in text


def test_events_previews_result_and_cancel(server, tmp_path):
    import make_sample

    src = tmp_path / "sample.pdf"
    make_sample.build(src)
    status, body, _ = _upload(server, "Lieferschein (Kopie).pdf", src.read_bytes())
    assert status == 200
    job = json.loads(body)
    assert job["pages"] >= 3 and job["filename"] == "Lieferschein (Kopie).pdf"
    assert _request(f"{server}/api/jobs/{job['id']}/pages/1/original.png?token={TOKEN}")[0] == 200

    events = []
    with urllib.request.urlopen(f"{server}/api/jobs/{job['id']}/events?token={TOKEN}", timeout=300) as resp:
        for raw in resp:
            line = raw.decode().strip()
            if line.startswith("data:"):
                events.append(json.loads(line[5:]))
                if events[-1]["type"] in ("done", "error", "cancelled"):
                    break
    types = [e["type"] for e in events]
    assert types[0] == "queued" and types[-1] == "done" and "page_done" in types
    assert [e["seq"] for e in events] == list(range(len(events)))
    assert _request(f"{server}/api/jobs/{job['id']}/pages/1/translated.png?token={TOKEN}")[0] == 200
    status, pdf, headers = _request(f"{server}/api/jobs/{job['id']}/result.pdf?token={TOKEN}")
    assert status == 200 and pdf.startswith(b"%PDF-")
    assert "Lieferschein%20%28Kopie%29.en.pdf" in headers["content-disposition"]

    # A second listener connecting after the end gets the whole history again.
    with urllib.request.urlopen(f"{server}/api/jobs/{job['id']}/events?token={TOKEN}", timeout=30) as resp:
        replay = [json.loads(l[5:]) for l in resp.read().decode().splitlines() if l.startswith("data:")]
    assert [e["type"] for e in replay] == types

    # Stopping a job: it ends as cancelled and has no result.
    status, body, _ = _upload(server, "stop-me.pdf", src.read_bytes())
    stop = json.loads(body)
    status, body, _ = _request(f"{server}/api/jobs/{stop['id']}?token={TOKEN}", method="DELETE")
    assert status == 200
    for _ in range(300):
        state = json.loads(_request(f"{server}/api/jobs/{stop['id']}?token={TOKEN}")[1])
        if state["status"] in ("done", "cancelled", "failed"):
            break
        time.sleep(0.2)
    assert state["status"] == "cancelled"
    assert _request(f"{server}/api/jobs/{stop['id']}/result.pdf?token={TOKEN}")[0] == 409
