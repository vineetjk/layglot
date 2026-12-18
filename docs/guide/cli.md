# CLI

```bash
layglot translate manual.pdf                     # writes manual.en.pdf
layglot translate manual.pdf -o out.pdf --pages 1-5
layglot translate manual.pdf --dual              # original and English pages side by side
layglot translate scan.pdf --ocr force           # treat every page as a scan
layglot translate panel.pdf --source zh --glossary electrical,my-terms.csv
```

## Using a server

With `--server` the file is uploaded to a Layglot server and translated there; the CLI shows progress and downloads the result.

```bash
layglot translate panel.pdf --server http://10.0.0.5:8000 --token change-me
```

## Options

| Option | |
| --- | --- |
| `-o, --output` | Output file (default `<name>.en.pdf` next to the input) |
| `--pages` | Pages to translate, e.g. `1-3,7` |
| `--dual` | Put each original page next to its translation |
| `--server`, `--token` | Translate on a server instead of here |
| `--api-base`, `--api-key`, `--model`, `--extra-body` | The model; see [Choosing a model](./models) |
| `--source`, `--target` | Languages. `--source zh` also makes scans and pictures read as Chinese |
| `--concurrency` | Requests sent to the model at the same time (default 4) |
| `--no-cache` | Do not reuse or store translations |
| `--glossary` | `electrical` (default), CSV files, or `none`; see [Glossaries](./glossary) |
| `--layout` | `drawing`, `document` or `auto`; see [Chinese electrical drawings](./drawings) |
| `--ocr`, `--ocr-langs` | See [Scans and pictures](./ocr) |
| `--backend echo` | Leave text as it is; for testing without a model |

Every option can also be set with a `LAYGLOT_*` variable; see [Configuration](/reference/configuration).

## Other commands

```bash
layglot doctor          # check the model, Tesseract and the Rust scanner
layglot serve           # the Python server; see Server
```
