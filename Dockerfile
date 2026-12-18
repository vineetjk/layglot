FROM python:3.12-slim

# Tesseract language packs to install. Add more (space separated, Debian names) with
#   docker build --build-arg OCR_LANGS="eng deu hin kan" .
ARG OCR_LANGS="eng deu fra spa ita por nld pol rus ukr ara hin kan tam tel chi-sim chi-tra jpn kor"

RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-osd fonts-dejavu-core \
    $(for l in $OCR_LANGS; do echo tesseract-ocr-$l; done) \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --create-home --uid 1000 layglot

USER layglot
ENV LAYGLOT_HOST=0.0.0.0 \
    LAYGLOT_PORT=8000 \
    LAYGLOT_DATA_DIR=/data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
ENTRYPOINT ["layglot"]
CMD ["serve"]
