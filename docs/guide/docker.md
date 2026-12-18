# Docker

The image holds the Rust server, the engine with its Rust scanner, Tesseract with the common language packs and a Chinese font for page previews.

```bash
git clone https://github.com/vineetjk/layglot.git
cd layglot
docker compose up -d
docker compose exec ollama ollama pull qwen2.5:7b-instruct
```

`docker-compose.yml` starts two services: `layglot` on port 8000 and `ollama` for the model. Uploads, results and the translation cache are kept in the `layglot-data` volume.

## Using a model server you already run

Remove the `ollama` service and set the model in the `layglot` service:

```yaml
environment:
  LAYGLOT_API_BASE: http://10.0.0.20:8001/v1
  LAYGLOT_MODEL: Qwen/Qwen2.5-72B-Instruct
  LAYGLOT_API_KEY: ""
```

## Asking for a token

```yaml
environment:
  LAYGLOT_ACCESS_TOKEN: change-me
```

The web client then asks for the token once and keeps it in the browser.

## GPU for Ollama

Uncomment the `deploy` block under the `ollama` service in `docker-compose.yml` (NVIDIA only, needs the NVIDIA Container Toolkit).

## More OCR languages

```bash
docker compose build --build-arg OCR_LANGS="eng chi-sim chi-sim-vert chi-tra jpn kor deu"
```

Names are Debian's `tesseract-ocr-*` package names.

## Using the CLI inside the container

```bash
docker compose cp panel.pdf layglot:/data/panel.pdf
docker compose exec layglot layglot translate /data/panel.pdf -o /data/panel.en.pdf --source zh
docker compose cp layglot:/data/panel.en.pdf .
```

## Ready-made image

Each release also publishes `ghcr.io/vineetjk/layglot:<version>` and `:latest`. To use it, replace `build: .` with `image: ghcr.io/vineetjk/layglot:latest` in `docker-compose.yml`.
