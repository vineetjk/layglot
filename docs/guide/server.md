# Server (Rust)

`layglot-server` hosts the web client and the [HTTP API](/reference/api) on your network. It is written in Rust (axum and tokio) and does everything around a translation: it accepts uploads, queues documents, streams progress, checks the access token and removes old jobs. Each document is translated by the engine in its own process:

```
layglot-server ──► python -m layglot worker run <job folder>
```

so a crash in one document never takes the server down, a job can be stopped at any time, and every engine setting (`LAYGLOT_API_BASE`, `LAYGLOT_MODEL`, OCR, glossary …) is passed through unchanged.

## Install

- **Docker**: the image runs it by default. See [Docker](./docker).
- **Release binaries** for Linux (x86-64 and ARM64), macOS (Apple silicon) and Windows on the [releases page](https://github.com/vineetjk/layglot/releases). The engine must also be installed with pip, see [Quick start](./quick-start).
- **From source**: `cargo build --release --manifest-path server/Cargo.toml`, then `server/target/release/layglot-server`.

The web client is built into the binary, so one file is all you copy.

## Run

```bash
layglot-server                                  # this computer only, http://127.0.0.1:8000
layglot-server --host 0.0.0.0 --token change-me # everyone on the network, with a token
layglot-server --python /opt/layglot/.venv/bin/python   # engine installed in a virtualenv
```

At start-up the server runs the engine once to check it is installed and prints the model and OCR it found. It warns when it listens on the network without a token.

## Options

| Option | Variable | Default | |
| --- | --- | --- | --- |
| `--host` | `LAYGLOT_HOST` | `127.0.0.1` | Address to listen on; `0.0.0.0` for the network |
| `--port` | `LAYGLOT_PORT` | `8000` | |
| `--token` | `LAYGLOT_ACCESS_TOKEN` | | Require this token for uploads and results |
| `--workers` | `LAYGLOT_WORKERS` | `2` | Documents translated at the same time |
| `--max-upload-mb` | `LAYGLOT_MAX_UPLOAD_MB` | `100` | Largest upload |
| `--job-ttl-hours` | `LAYGLOT_JOB_TTL_HOURS` | `24` | Finished jobs are removed after this |
| `--data-dir` | `LAYGLOT_DATA_DIR` | `~/.layglot` | Uploads, results, translation cache |
| `--python` | `LAYGLOT_PYTHON` | `python3` (`python` on Windows) | Interpreter that has the engine |
| `--web-dir` | `LAYGLOT_WEB_DIR` | | Serve the web client from a folder instead |

Logging: `LAYGLOT_LOG=debug layglot-server` (any `tracing` filter works).

## The Python server

`layglot serve` is the original server written in Python (FastAPI). It has the same API and the same web client and stays for setups where only Python is available, and for its interactive API docs at `/api/docs`. The Rust server is the one the Docker image and releases use.

## Running as a service (systemd)

```ini
[Unit]
Description=Layglot
After=network-online.target

[Service]
User=layglot
Environment=LAYGLOT_HOST=0.0.0.0
Environment=LAYGLOT_ACCESS_TOKEN=change-me
Environment=LAYGLOT_API_BASE=http://localhost:11434/v1
Environment=LAYGLOT_MODEL=qwen2.5:7b-instruct
Environment=LAYGLOT_PYTHON=/opt/layglot/.venv/bin/python
ExecStart=/usr/local/bin/layglot-server
Restart=on-failure

[Install]
WantedBy=multi-user.target
```
