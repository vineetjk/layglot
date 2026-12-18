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
- **Built for engineering drawings**, above all Chinese electrical schematics where Chinese
  and English sit side by side: only the Chinese is replaced, every English label, part
  number, net name, unit and designator stays exactly as it was. See
  [Chinese electrical drawings](#chinese-electrical-drawings).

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

## Chinese electrical drawings

Layglot's main use is long sets of electrical schematics from Chinese suppliers, where
Chinese labels and English codes are mixed on every sheet:

```bash
layglot translate panel-drawings.pdf --source zh            # 300 sheets, in place
layglot translate panel-drawings.pdf --glossary my-terms.csv,electrical
```

What it does on a drawing:

- **Replaces only the Chinese.** On a vector page each label is found by its own drawing
  operators, and only the operators that paint Chinese are removed. `QF1`, `NXB-63 3P C32`,
  `AC380V`, `XT1-3`, `24VDC` and any English text are the original PDF objects, untouched.
  Inside a label, codes and values are masked before translation and put back unchanged.
- **Keeps each label in its box.** The English gets the room around the label up to the next
  wire, text or table rule; it is shrunk, wrapped and, when it still does not fit, shortened
  with standard abbreviations (`Pwr distr. diagram`) and then by the model.
- **Rotated and vertical text** on vector pages (labels along a wire, vertical cabinet names)
  is translated and drawn in the same direction.
- **Title blocks, parts lists and tables** are read cell by cell; a table rule is never
  crossed.
- **Scanned sheets, nameplates, warning signs and CAD text turned into outlines** are read
  with OCR (Chinese and English together). Chinese labels are painted over and replaced; the
  English and the codes next to them keep the picture's own ink, so an OCR misread can never
  change a part number. Notes are read again line by line so each one is translated as a
  whole sentence.
- **Electrical glossary.** A built-in list of a few hundred terms (断路器 → Circuit breaker,
  中间继电器 → Auxiliary relay, 端子排 → Terminal block …) is used directly for whole labels
  and given to the model as hints for the rest, so the same term is translated the same way
  on every sheet. Add your own CSV files (`source,target` per line) with `--glossary`.
- **Fast on long sets.** Repeated labels are translated once (and cached between runs),
  requests go to the model in parallel, and pages are processed in chunks so memory stays
  flat on long files.

### The Rust part

PDF content streams from CAD tools can be tens of megabytes per sheet, and reading them
byte by byte is the one part of the work that Python is slow at. That part, the content
stream scanner, is written in Rust (`native/`, built with PyO3):

- it tokenises each content stream and follows the graphics and text state to find where
  every text operator lands on the page, which Form XObjects are drawn where, and every
  table rule and wire;
- it also decodes ASCII85-encoded streams, which some drawing tools produce and which
  Python's decoder handles slowly.

Measured on 300 generated A3 schematic sheets (17 MB, with OCR and the model left out),
reading and rebuilding the pages took 61 s with the Python scanner and 22 s with the Rust
one; the scanner itself is about 10 times faster. The Rust version returns exactly the same
results as the Python one (the tests compare them, also on damaged streams), and Layglot
falls back to Python when the extension is not installed. Everything else (OCR, layout,
the model calls) already runs in native libraries or waits on the model, so it stays in
Python.

```bash
pip install ./native        # needs a Rust toolchain (https://rustup.rs); the Docker image includes it
layglot doctor              # shows "Fast scanner (Rust): installed"
```

Scanned sheets take a few seconds each for OCR; vector sheets take a fraction of a second
before the model.

## Configuration

Every setting can be given as an environment variable (or in a `.env` file you source).
See [.env.example](.env.example).

| Variable | Default | What it does |
| --- | --- | --- |
| `LAYGLOT_API_BASE` | `http://localhost:11434/v1` | OpenAI-compatible endpoint |
| `LAYGLOT_MODEL` | `qwen2.5:7b-instruct` | Model name on that endpoint |
| `LAYGLOT_API_KEY` | | API key, if the endpoint needs one |
| `LAYGLOT_EXTRA_BODY` | | JSON added to every request, e.g. `{"chat_template_kwargs": {"enable_thinking": false}}` for thinking models |
| `LAYGLOT_SOURCE_LANG` | `auto` | Source language if known, e.g. `zh` |
| `LAYGLOT_TARGET_LANG` | `en` | Target language. English is the tested one |
| `LAYGLOT_GLOSSARY` | `electrical` | Built-in terms, your CSV files (comma separated), or `none` |
| `LAYGLOT_LAYOUT` | `auto` | `drawing` keeps every label separate, `document` joins lines into paragraphs |
| `LAYGLOT_CONCURRENCY` | `4` | Requests sent to the model at the same time |
| `LAYGLOT_CACHE` | `true` | Reuse translations of text seen before |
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
- On scanned sheets, sideways and vertical Chinese labels are not read yet (on vector pages
  they are). Very small or faint scanned text can be misread; such labels stay in Chinese
  rather than being guessed.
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

The tests build sample PDFs (German, Spanish, a table, a picture with French text and a
scanned page; and five sheets of Chinese electrical drawings: vector, scanned, a parts list,
pictures and outlined CAD text) and run them through a stand-in model server that returns
fixed translations, so no GPU or model is needed. `python tests/make_schematics.py big.pdf
--pages 300` builds a long set for speed tests.

## Licence

Layglot is released under the [Apache License 2.0](LICENSE). The name and logo are covered by
[TRADEMARKS.md](TRADEMARKS.md).
