# Quick start

There are three ways to run Layglot. All of them need a model; the quickest is [Ollama](https://ollama.com) with `qwen2.5:7b-instruct`. See [Choosing a model](./models).

## Docker (a shared server)

```bash
git clone https://github.com/vineetjk/layglot.git
cd layglot
docker compose up -d
docker compose exec ollama ollama pull qwen2.5:7b-instruct
```

Open `http://<server-address>:8000` from any computer on the network. More in [Docker](./docker).

## pip (one computer)

You need Python 3.10 or newer and, for scans and pictures, Tesseract.

```bash
# Debian / Ubuntu
sudo apt install tesseract-ocr tesseract-ocr-osd tesseract-ocr-chi-sim tesseract-ocr-chi-sim-vert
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

For the faster drawing reader, also install the Rust scanner (needs a [Rust toolchain](https://rustup.rs)):

```bash
pip install "git+https://github.com/vineetjk/layglot.git#subdirectory=native"
```

## Server binary (a shared server without Docker)

Download `layglot-server` for your platform from the [releases page](https://github.com/vineetjk/layglot/releases), install the engine with pip as above, then:

```bash
layglot-server --host 0.0.0.0 --token change-me
```

More in [Server](./server).

## Check it works

`layglot doctor` lists the model endpoint, Tesseract and its languages, and whether the Rust scanner is installed. `layglot doctor --backend echo` checks everything except the model.
