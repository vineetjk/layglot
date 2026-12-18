# Configuration

Every setting can be given as an environment variable. The CLI options of the same name win over the variables. On a server, the engine settings are read by each translation, so changing them needs only a server restart.

## Model

| Variable | Default | |
| --- | --- | --- |
| `LAYGLOT_API_BASE` | `http://localhost:11434/v1` | OpenAI-compatible endpoint |
| `LAYGLOT_MODEL` | `qwen2.5:7b-instruct` | Model name on that endpoint |
| `LAYGLOT_API_KEY` | | API key, if the endpoint needs one |
| `LAYGLOT_EXTRA_BODY` | | JSON added to every request, e.g. `{"chat_template_kwargs": {"enable_thinking": false}}` |
| `LAYGLOT_CONCURRENCY` | `4` | Requests sent to the model at the same time |
| `LAYGLOT_CACHE` | `true` | Reuse translations of text seen before |

## Translation

| Variable | Default | |
| --- | --- | --- |
| `LAYGLOT_SOURCE_LANG` | `auto` | Source language if known, e.g. `zh` |
| `LAYGLOT_TARGET_LANG` | `en` | Target language. English is the tested one |
| `LAYGLOT_GLOSSARY` | `electrical` | Built-in terms, your CSV files (comma separated), or `none` |
| `LAYGLOT_LAYOUT` | `auto` | `drawing`, `document` or `auto` |
| `LAYGLOT_OCR` | `auto` | `auto`, `force` or `off` |
| `LAYGLOT_OCR_LANGS` | `auto` | Tesseract languages; `auto` picks them from the script found |
| `LAYGLOT_NATIVE` | on | `0` turns the Rust scanner off, for comparison |

## Server

These are read by `layglot-server` and by `layglot serve`.

| Variable | Default | |
| --- | --- | --- |
| `LAYGLOT_HOST` / `LAYGLOT_PORT` | `127.0.0.1` / `8000` | Where the server listens |
| `LAYGLOT_ACCESS_TOKEN` | | If set, uploads and results need this token |
| `LAYGLOT_WORKERS` | `2` | Documents translated at the same time |
| `LAYGLOT_MAX_UPLOAD_MB` | `100` | Largest upload accepted |
| `LAYGLOT_JOB_TTL_HOURS` | `24` | Finished jobs are removed after this (Rust server) |
| `LAYGLOT_DATA_DIR` | `~/.layglot` | Uploads, results and the translation cache |
| `LAYGLOT_PYTHON` | `python3` | Interpreter with the engine installed (Rust server) |
| `LAYGLOT_WEB_DIR` | | Serve the web client from this folder (Rust server) |
| `LAYGLOT_LOG` | `info` | Log filter for the Rust server, e.g. `debug` |

See [.env.example](https://github.com/vineetjk/layglot/blob/main/.env.example) for a file you can copy.
