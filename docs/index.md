---
layout: home

hero:
  name: Layglot
  text: Translate documents. Keep the layout.
  tagline: Self-hosted, in-place PDF translation into English with your own model. Built first for long sets of Chinese electrical drawings, where only the Chinese is replaced and every code stays as it was.
  image:
    src: /logo-mark.svg
    alt: Layglot
  actions:
    - theme: brand
      text: Get started
      link: /guide/quick-start
    - theme: alt
      text: See the results
      link: /results
    - theme: alt
      text: GitHub
      link: https://github.com/vineetjk/layglot

features:
  - icon: 📐
    title: Only the Chinese is replaced
    details: QF1, NXB-63 3P C32, AC380V and every English label are the original PDF objects, untouched. Codes inside a label are masked before translation and put back unchanged.
  - icon: 🔍
    title: Scans and pictures too
    details: Scanned sheets, nameplates, warning signs and CAD text turned into outlines are read with OCR, painted over and replaced in the same spot.
  - icon: 📚
    title: Electrical glossary
    details: About 200 built-in terms (断路器 → Circuit breaker, 端子排 → Terminal block …) plus your own CSV lists, so a term reads the same on every sheet.
  - icon: 🖥️
    title: Your network, your model
    details: A Rust server hosts the web client and API. Any OpenAI-compatible model works, from Ollama and vLLM on your own GPU to a hosted API.
  - icon: ⚡
    title: Built for long sets
    details: Repeated labels are translated once, requests run in parallel and a Rust scanner reads heavy CAD content streams about twice as fast.
  - icon: 🔓
    title: Open source
    details: Apache-2.0. CLI, web client, Docker image and server binaries for Linux, macOS and Windows are built by CI on every push.
---

<div class="lg-section">

## What it does to a drawing

Five generated A3 sheets that copy what CAD exports look like. Drag the handle to compare the original with Layglot's output.

<ModelNote />

<ResultsGallery compact />

[See every sheet, the close-ups and the known gaps →](/results)

</div>

<div class="lg-section">

## Evidence

<Evidence />

</div>

<div class="lg-section">

## Roadmap

<Roadmap />

[More on the roadmap →](/roadmap)

</div>

<div class="lg-section">

## Try it in two minutes

```bash
git clone https://github.com/vineetjk/layglot.git
cd layglot
docker compose up -d
docker compose exec ollama ollama pull qwen2.5:7b-instruct
```

Open `http://<server-address>:8000`, drop a PDF and watch each page turn into English. [Other ways to install →](/guide/quick-start)

</div>
