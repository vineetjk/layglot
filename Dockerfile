# Stage 1: build the Rust scanner (layglot_native) as a wheel.
FROM python:3.12-slim AS native
RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
ENV PATH="/root/.cargo/bin:${PATH}"
RUN pip install --no-cache-dir "maturin>=1.5,<2"
WORKDIR /build
COPY native ./native
RUN maturin build --release --manifest-path native/Cargo.toml -o /wheels

# Stage 2: the app.
FROM python:3.12-slim

# Tesseract language packs to install. Add more (space separated, Debian names) with
#   docker build --build-arg OCR_LANGS="eng deu hin kan" .
ARG OCR_LANGS="eng deu fra spa ita por nld pol rus ukr ara hin kan tam tel chi-sim chi-sim-vert chi-tra jpn kor"

RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-osd fonts-dejavu-core \
    $(for l in $OCR_LANGS; do echo tesseract-ocr-$l; done) \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=native /wheels /wheels
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir /wheels/*.whl . && rm -rf /wheels && useradd --create-home --uid 1000 layglot

USER layglot
ENV LAYGLOT_HOST=0.0.0.0 \
    LAYGLOT_PORT=8000 \
    LAYGLOT_DATA_DIR=/data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
ENTRYPOINT ["layglot"]
CMD ["serve"]
