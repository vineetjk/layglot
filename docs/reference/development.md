# Development and CI

## Setting up

```bash
git clone https://github.com/vineetjk/layglot.git
cd layglot
pip install -e ".[dev]" ./native
cargo build --manifest-path server/Cargo.toml
```

The tests need Tesseract with the Chinese, German, French and Spanish packs, and the CJK fonts the sample files use:

```bash
sudo apt install tesseract-ocr tesseract-ocr-osd tesseract-ocr-chi-sim tesseract-ocr-chi-sim-vert \
  tesseract-ocr-deu tesseract-ocr-fra tesseract-ocr-spa fonts-dejavu-core fonts-noto-cjk fonts-wqy-zenhei
```

## Tests

```bash
pytest                                              # engine, Python server, and the Rust server if built
cargo test --manifest-path server/Cargo.toml
cargo clippy --manifest-path server/Cargo.toml -- -D warnings
```

The tests build sample PDFs (German, Spanish, a table, a picture with French text and a scanned page; and five sheets of Chinese electrical drawings: vector, scanned, a parts list, pictures and outlined CAD text) and run them through a stand-in model server that returns fixed translations, so no GPU or model is needed. `tests/test_server.py` starts the Rust server against the same stand-in and checks uploads, the token, events, previews, downloads and stopping a job.

`python tests/make_schematics.py big.pdf --pages 300` builds a long set for speed tests.

## Docs

```bash
cd docs
npm ci
npm run dev        # http://localhost:5173/layglot/
```

Pictures and numbers on the [Results](/results) page come from `docs/scripts/make_results.py`; run it again after changing the engine.

## GitHub Actions

| Workflow | When | What |
| --- | --- | --- |
| `ci.yml` | Every push and pull request | Engine tests on Python 3.10 and 3.13; server build, clippy and tests on Linux x86-64 and ARM64, macOS and Windows; client package build and install check; engine wheels; Docker image build and smoke test; docs build |
| `release.yml` | A `v*` tag | Checks the tag matches the versions, then publishes the client package, engine wheels, server binaries and checksums to a GitHub release, and the Docker image to `ghcr.io/vineetjk/layglot` |
| `docs.yml` | Push to `main` that changes `docs/` | Builds this site and publishes it to GitHub Pages |

Every CI run keeps its build outputs (server binaries, client package, wheels) as downloadable artifacts.

## Making a release

1. Set the same version in `pyproject.toml`, `src/layglot/__init__.py`, `native/Cargo.toml`, `native/pyproject.toml` and `server/Cargo.toml`.
2. `git tag v0.3.0 && git push origin v0.3.0`.
