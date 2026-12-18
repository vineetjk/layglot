<p align="center">
  <img src="assets/logo.svg" alt="Layglot" width="300">
</p>

<p align="center">
  <b>Translate documents into English and keep the layout.</b><br>
  Self-hosted, works on your own network, with your own model.
</p>

---

Drop in a PDF in any language and Layglot gives it back in English, page for page: headings
stay headings, tables stay tables, pictures stay where they were. It also reads **scanned
pages** and **text inside pictures** (labels, diagrams, warning signs), translates them and
puts the English back in the same spot.

Everything runs on your own machine or server. Documents never leave it unless the model you
point Layglot at is a hosted one.

- **Web client**: drag a PDF onto the page and watch each page turn into English as it is
  translated, side by side with the original. Download the finished PDF.
- **CLI**: translate files from a terminal or a script, here or against a Layglot server on
  the network.
- **Any model**: anything that speaks the OpenAI chat API works: Ollama, vLLM, llama.cpp,
  LM Studio, LiteLLM, or a hosted API.
- **Any language in, English out.** More target languages are planned.

## Quick start

### With Docker (recommended for a shared server)

```bash
git clone https://github.com/vineetjk/layglot.git
cd layglot
docker compose up -d
docker compose exec ollama ollama pull qwen2.5:7b-instruct
```

Open `http://<server-address>:8000` from any computer on the network.

To use a model server you already run, set `LAYGLOT_API_BASE` and `LAYGLOT_MODEL` in
`docker-compose.yml` and remove the `ollama` service.

### With pip

Layglot needs Python 3.10+ and, for scanned pages and pictures, Tesseract:

```bash
# Debian / Ubuntu
sudo apt install tesseract-ocr tesseract-ocr-osd tesseract-ocr-deu tesseract-ocr-fra   # plus the languages you need
# macOS
brew install tesseract tesseract-lang

pip install git+https://github.com/vineetjk/layglot.git
```

Point it at your model and check that everything is found:

```bash
export LAYGLOT_API_BASE=http://localhost:11434/v1
export LAYGLOT_MODEL=qwen2.5:7b-instruct
layglot doctor
```

## Web client

```bash
layglot serve                      # this computer only, http://127.0.0.1:8000
layglot serve --host 0.0.0.0       # everyone on the network
layglot serve --host 0.0.0.0 --token change-me   # ask for a token first
```

Drop a PDF on the page. The original pages show at once; each one is replaced by its English
version as soon as it is done, so you can start reading before the whole file is finished.

## CLI

```bash
layglot translate manual.pdf                     # writes manual.en.pdf
layglot translate manual.pdf -o out.pdf --pages 1-5
layglot translate manual.pdf --dual              # original and English pages interleaved
layglot translate scan.pdf --ocr force           # treat every page as a scan
layglot translate manual.pdf --server http://10.0.0.5:8000 --token change-me   # use a server
```

Run `layglot translate --help` for every option.

## Configuration

Every setting can be given as an environment variable (or in a `.env` file you source).
See [.env.example](.env.example).

| Variable | Default | What it does |
| --- | --- | --- |
| `LAYGLOT_API_BASE` | `http://localhost:11434/v1` | OpenAI-compatible endpoint |
| `LAYGLOT_MODEL` | `qwen2.5:7b-instruct` | Model name on that endpoint |
| `LAYGLOT_API_KEY` | | API key, if the endpoint needs one |
| `LAYGLOT_EXTRA_BODY` | | JSON added to every request, e.g. `{"chat_template_kwargs": {"enable_thinking": false}}` for thinking models |
| `LAYGLOT_OCR` | `auto` | `auto` reads scans and pictures, `force` OCRs every page, `off` skips OCR |
| `LAYGLOT_OCR_LANGS` | `auto` | Tesseract languages; `auto` picks them from the detected script |
| `LAYGLOT_HOST` / `LAYGLOT_PORT` | `127.0.0.1` / `8000` | Where the server listens |
| `LAYGLOT_ACCESS_TOKEN` | | If set, the API and web client ask for this token |
| `LAYGLOT_WORKERS` | `2` | Documents translated at the same time |
| `LAYGLOT_MAX_UPLOAD_MB` | `100` | Largest upload accepted |
| `LAYGLOT_DATA_DIR` | `~/.layglot` | Where uploads and results are kept (removed after 24 hours) |

### Choosing a model

Larger models usually handle technical and legal wording better, so try a few on your own
documents. Models that "think" before answering are much faster with thinking turned off
(see `LAYGLOT_EXTRA_BODY`).

## How it works

```
PDF ──► read each page ─┬─ text layer ──────────────► blocks ─┐
                        ├─ scanned page ─► OCR ─────► blocks ─┼─► translate in batches ─► draw English in the same boxes ─► PDF
                        └─ pictures ─────► OCR ─────► blocks ─┘        (your model)
```

1. **Read.** Words from the PDF's text layer are grouped into lines, table cells and
   paragraphs. Pages that are only an image are treated as scans. Pictures on normal pages
   are OCR'd separately, so labels inside diagrams and photos are found too.
2. **Translate.** Blocks are sent to the model in batches as a JSON list, so a page costs a
   few requests. Numbers, codes and part numbers are kept as they are.
3. **Rebuild.** The original text is removed from the page (images, lines and backgrounds
   stay untouched) and the English is drawn in the same boxes, shrunk to fit where needed.
   Text from scans and pictures is painted over with the colour sampled around it, then
   replaced. The output has a real, searchable English text layer.

### Current limits

- PDF only for now. Word, PowerPoint and Excel files are next.
- Rotated text is kept in the original language.
- Translated text uses DejaVu Sans, so the original typeface is not kept.
- OCR quality depends on the installed Tesseract language packs; the Docker image installs
  the common ones (see `OCR_LANGS` in the `Dockerfile`).

## API

The web client uses a small HTTP API you can call from your own tools. Interactive docs are at
`/api/docs` on a running server.

| Method | Path | |
| --- | --- | --- |
| `POST` | `/api/jobs` | Upload a PDF (`multipart/form-data`, field `file`) |
| `GET` | `/api/jobs/{id}/events` | Progress as Server-Sent Events |
| `GET` | `/api/jobs/{id}/pages/{n}/original.png` · `translated.png` | Page previews |
| `GET` | `/api/jobs/{id}/result.pdf` | The translated PDF |
| `DELETE` | `/api/jobs/{id}` | Stop a job |

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests build a sample PDF (German, Spanish, a table, a picture with French text and a
scanned page) and run it through a stand-in model server, so no GPU is needed.

## Licence

Layglot is released under the [Apache License 2.0](LICENSE). The name and logo are covered by
[TRADEMARKS.md](TRADEMARKS.md).
