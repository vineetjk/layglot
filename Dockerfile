# Stage 1: build the Rust parts: the engine's content-stream scanner (a Python wheel)
# and the network server (layglot-server).
FROM python:3.12-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
ENV PATH="/root/.cargo/bin:${PATH}"
RUN pip install --no-cache-dir "maturin>=1.5,<2"
WORKDIR /build
COPY native ./native
RUN maturin build --release --manifest-path native/Cargo.toml -o /wheels
COPY server ./server
COPY src/layglot/web ./src/layglot/web
RUN cargo build --release --locked --manifest-path server/Cargo.toml

# Stage 2: the app.
FROM python:3.12-slim

# Tesseract language packs to install. Add more (space separated, Debian names) with
#   docker build --build-arg OCR_LANGS="eng deu hin kan" .
ARG OCR_LANGS="eng deu fra spa ita por nld pol rus ukr ara hin kan tam tel chi-sim chi-sim-vert chi-tra jpn kor"

# fonts-wqy-zenhei: drawings often use Chinese fonts that are not embedded in the PDF;
# without a Chinese font installed, their page previews show empty boxes.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-osd fonts-dejavu-core fonts-wqy-zenhei \
    $(for l in $OCR_LANGS; do echo tesseract-ocr-$l; done) \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=build /wheels /wheels
COPY --from=build /build/server/target/release/layglot-server /usr/local/bin/layglot-server
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir /wheels/*.whl . && rm -rf /wheels && useradd --create-home --uid 1000 layglot \
 && mkdir -p /data && chown layglot:layglot /data

USER layglot
ENV LAYGLOT_HOST=0.0.0.0 \
    LAYGLOT_PORT=8000 \
    LAYGLOT_DATA_DIR=/data \
    LAYGLOT_PYTHON=python3
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
# The Rust server hosts the web client and API; `layglot` (the CLI) is in the image too:
#   docker compose exec layglot layglot translate /data/in.pdf -o /data/out.pdf
CMD ["layglot-server"]
