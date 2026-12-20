<p align="center">
  <img src="assets/logo.svg" alt="Layglot" width="300">
</p>

<p align="center">
  <b>Translate documents into English and keep the layout.</b><br>
  Self-hosted, works on your own network, with your own model.
</p>

<p align="center">
  <a href="https://github.com/vineetjk/layglot/actions/workflows/ci.yml"><img src="https://github.com/vineetjk/layglot/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/vineetjk/layglot/releases"><img src="https://img.shields.io/github/v/release/vineetjk/layglot?include_prereleases&label=release" alt="Release"></a>
  <a href="https://vineetjk.github.io/layglot/"><img src="https://img.shields.io/badge/docs-vineetjk.github.io%2Flayglot-312E81" alt="Docs"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-Apache--2.0-14B8A6" alt="Apache-2.0"></a>
</p>

<p align="center">
  <a href="https://vineetjk.github.io/layglot/">Documentation</a> ·
  <a href="https://vineetjk.github.io/layglot/results">Results</a> ·
  <a href="https://vineetjk.github.io/layglot/roadmap">Roadmap</a> ·
  <a href="https://github.com/vineetjk/layglot/releases">Downloads</a>
</p>

---

Drop in a PDF in any language and Layglot gives it back in English, page for page: headings
stay headings, tables stay tables, pictures stay where they were. It also reads **scanned
pages** and **text inside pictures** (labels, diagrams, warning signs), translates them and
puts the English back in the same spot.

Everything runs on your own machine or server. Documents never leave it unless the model you
point Layglot at is a hosted one.

- **Built for engineering drawings**, above all long sets of Chinese electrical schematics
  where Chinese and English sit side by side: only the Chinese is replaced, every English
  label, part number, net name, unit and designator stays exactly as it was.
- **Server**: a Rust server hosts the web client and the HTTP API on your network and runs
  the engine for each document.
- **Web client**: drag a PDF onto the page and watch each page turn into English as it is
  translated, side by side with the original. Download the finished PDF.
- **CLI**: translate files from a terminal or a script, here or against a Layglot server.
- **Any model**: anything that speaks the OpenAI chat API works: Ollama, vLLM, llama.cpp,
  LM Studio, LiteLLM, or a hosted API.
- **Any language in, English out.** More target languages are on the roadmap.

<p align="center">
  <img src="docs/public/results/closeup2-before.webp" alt="Control circuit labels, original" width="49%">
  <img src="docs/public/results/closeup2-after.webp" alt="Control circuit labels, translated by Layglot" width="49%">
  <br><sub>A generated test sheet before and after. Designators, wire numbers and English labels are the
  original PDF objects. The English comes from the built-in glossary and Qwen2.5 7B Instruct, a small
  model run on 4 CPU cores; see <a href="https://vineetjk.github.io/layglot/results">Results</a>.</sub>
</p>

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
`docker-compose.yml` and remove the `ollama` service. Each release also publishes the image as
`ghcr.io/vineetjk/layglot`.

### With pip

Layglot needs Python 3.10+ and, for scanned pages and pictures, Tesseract:

```bash
# Debian / Ubuntu
sudo apt install tesseract-ocr tesseract-ocr-osd tesseract-ocr-chi-sim tesseract-ocr-chi-sim-vert   # plus the languages you need
# macOS
brew install tesseract tesseract-lang

pip install git+https://github.com/vineetjk/layglot.git
```

Point it at your model and check that everything is found:

```bash
export LAYGLOT_API_BASE=http://localhost:11434/v1
export LAYGLOT_MODEL=qwen2.5:7b-instruct
layglot doctor
layglot translate panel-drawings.pdf --source zh     # writes panel-drawings.en.pdf
```

## Server

`layglot-server` is written in Rust. It accepts uploads, queues documents, streams progress
to the web client and the CLI, checks the access token and removes old jobs. Each document is
translated by the engine (this Python package) in its own process, so every engine setting is
passed through unchanged.

```bash
layglot-server                                   # this computer only, http://127.0.0.1:8000
layglot-server --host 0.0.0.0 --token change-me  # everyone on the network, with a token
```

The Docker image runs it by default. For other setups, download the binary for Linux, macOS
or Windows from the [releases page](https://github.com/vineetjk/layglot/releases), or build it
with `cargo build --release --manifest-path server/Cargo.toml`. It needs the engine installed
with pip; `--python` (or `LAYGLOT_PYTHON`) points it at the right interpreter.

`layglot serve` is the original Python server with the same API and web client; it stays for
setups where only Python is available. See [Server](https://vineetjk.github.io/layglot/guide/server).

## CLI

```bash
layglot translate manual.pdf                     # writes manual.en.pdf
layglot translate manual.pdf -o out.pdf --pages 1-5
layglot translate manual.pdf --dual              # original and English pages side by side
layglot translate scan.pdf --ocr force           # treat every page as a scan
layglot translate manual.pdf --server http://10.0.0.5:8000 --token change-me   # use a server
```

Run `layglot translate --help` for every option.

## Chinese electrical drawings

```bash
layglot translate panel-drawings.pdf --source zh
layglot translate panel-drawings.pdf --glossary electrical,my-terms.csv
```

What it does on a drawing:

- **Replaces only the Chinese.** On a vector page each label is found by its own drawing
  operators, and only the operators that paint Chinese are removed. `QF1`, `NXB-63 3P C32`,
  `AC380V`, `XT1-3`, `24VDC` and any English text are the original PDF objects, untouched.
  Inside a label, codes and values are masked before translation and put back unchanged.
- **Keeps each label in its box.** The English gets the room around the label up to the next
  wire, text or table rule; it is shrunk, wrapped and, when it still does not fit, shortened
  with standard abbreviations (`Pwr distr. diagram`) and then by the model.
- **Rotated and vertical text** on vector pages is translated and drawn in the same direction.
- **Title blocks, parts lists and tables** are read cell by cell; a table rule is never crossed.
- **Scanned sheets, nameplates, warning signs and CAD text turned into outlines** are read
  with OCR. Chinese labels are painted over and replaced; the English and the codes next to
  them keep the picture's own ink, so an OCR misread can never change a part number.
- **Electrical glossary.** About 200 built-in terms (断路器 → Circuit breaker,
  中间继电器 → Auxiliary relay, 端子排 → Terminal block …) are used directly for whole labels
  and given to the model as hints for the rest. Add your own CSV files (`source,target` per
  line) with `--glossary`; a list named later wins over an earlier one.
- **Fast on long sets.** Repeated labels are translated once (and cached between runs),
  requests go to the model in parallel, pages are processed in chunks, and a Rust scanner
  reads the heavy CAD content streams.

## Results

The [Results page](https://vineetjk.github.io/layglot/results) shows five generated drawing
sheets and a mixed-language manual before and after, close-ups, the known gaps, and these
numbers (measured with `docs/scripts/make_results.py` and `docs/scripts/bench.py`):

| | |
| --- | --- |
| Labels translated on 5 sheets | 229 (175 from the glossary, 54 by the model, 76 read by OCR) |
| Labels left exactly as they were | 258; all 9 codes checked appear as often before as after |
| Chinese left in the output's text layer | 0 on every sheet (the scanned sheet has no text layer; some Chinese is still visible on it) |
| Model time, Qwen2.5 7B Instruct Q4_K_M on 4 CPU cores, no GPU | 161 s for the 5 sheets, 113 s for the 3-page manual |
| 300 A3 sheets (17 MB), model and OCR left out | 22.8 s with the Python scanner, 11.5 s with the Rust one (4 CPU cores) |

The model answers in those pictures come from Qwen2.5 7B Instruct (Q4_K_M) served by llama.cpp on
4 CPU cores with no GPU, a deliberately small setup. It gets most labels and notes right, with slips a
larger model avoids: 至PLC输入 became "to input PLC", 张工 "Zhang Engineer", 图 1 "Diagram 1", and three
short French lines in the manual were left as they were. Run
`docs/scripts/make_results.py --api-base … --model …` to make the same pictures with your own model.

## Configuration

Every setting can be given as an environment variable. See [.env.example](.env.example) and
[Configuration](https://vineetjk.github.io/layglot/reference/configuration).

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
| `LAYGLOT_JOB_TTL_HOURS` | `24` | Finished jobs are removed after this |
| `LAYGLOT_DATA_DIR` | `~/.layglot` | Where uploads, results and the translation cache are kept |
| `LAYGLOT_PYTHON` | `python3` | Interpreter with the engine, for `layglot-server` |

## How it works

```
 Browser / CLI ──HTTP──► layglot-server (Rust) ──► python -m layglot worker run ──► your model
                          uploads, queue, events,     one process per document      (OpenAI API)
                          token, clean-up

PDF ──► read each page ─┬─ text layer ──────────────► blocks ─┐
                        ├─ scanned page ─► OCR ─────► blocks ─┼─► glossary ─► model ─► draw English in the same boxes ─► PDF
                        └─ pictures ─────► OCR ─────► blocks ─┘
```

1. **Read.** Content streams are read (by the Rust scanner in `native/` when installed) to
   find every label, wire and table rule. Pages that are only an image are treated as scans;
   pictures on normal pages are OCR'd separately.
2. **Translate.** Codes are masked, glossary terms are used directly, and the rest goes to the
   model in batches as a JSON list.
3. **Rebuild.** Only the translated text is removed from the page and the English is drawn
   in the same boxes. The output has a real, searchable English text layer.

More in [How it works](https://vineetjk.github.io/layglot/reference/architecture) and
[The Rust parts](https://vineetjk.github.io/layglot/reference/rust).

## Current limits

- PDF only for now. Word, PowerPoint and Excel files are on the roadmap.
- On scanned sheets, sideways and vertical Chinese labels are not read yet (on vector pages
  they are), and short labels inside pictures can be missed. Such labels stay in Chinese
  rather than being guessed.
- Translated text uses DejaVu Sans, so the original typeface is not kept.
- OCR quality depends on the installed Tesseract language packs.

## Roadmap

- **Next:** real model results on the docs site, sideways and small Chinese labels on scans,
  labels inside pictures that OCR misses today, a review mode to fix labels before the PDF is
  written, Word, Excel and PowerPoint files.
- **Later:** other target languages, DXF and DWG drawings, batch and watch folders on the
  server, users and per-team glossaries, an optional desktop app.

See the [Roadmap](https://vineetjk.github.io/layglot/roadmap).

## API

The web client uses a small HTTP API you can call from your own tools. See
[HTTP API](https://vineetjk.github.io/layglot/reference/api).

| Method | Path | |
| --- | --- | --- |
| `POST` | `/api/jobs` | Upload a PDF (`multipart/form-data`, field `file`) |
| `GET` | `/api/jobs/{id}/events` | Progress as Server-Sent Events |
| `GET` | `/api/jobs/{id}/pages/{n}/original.png` · `translated.png` | Page previews |
| `GET` | `/api/jobs/{id}/result.pdf` | The translated PDF |
| `DELETE` | `/api/jobs/{id}` | Stop a job |

## Development

```bash
pip install -e ".[dev]" ./native                   # needs a Rust toolchain for ./native
cargo build --manifest-path server/Cargo.toml
pytest                                             # also tests the Rust server once it is built
cargo test --manifest-path server/Cargo.toml
cd docs && npm ci && npm run dev                   # the documentation site
```

The tests build sample PDFs (German, Spanish, a table, a picture with French text and a
scanned page; and five sheets of Chinese electrical drawings) and run them through a stand-in
model server that returns fixed translations, so no GPU or model is needed. They need
Tesseract with the Chinese, German, French and Spanish packs and the `fonts-noto-cjk` and
`fonts-wqy-zenhei` fonts. See [Development and CI](https://vineetjk.github.io/layglot/reference/development).

GitHub Actions run on every push: engine tests, the server on Linux, macOS and Windows, the
client package, engine wheels, the Docker image and the docs. A `v*` tag publishes a release
with all of them, and changes to `docs/` publish the documentation site.

## Licence

Layglot is released under the [Apache License 2.0](LICENSE). The name and logo are covered by
[TRADEMARKS.md](TRADEMARKS.md).
