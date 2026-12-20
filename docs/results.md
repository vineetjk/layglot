---
outline: [2, 3]
---

# Results

Every picture on this page is produced by `docs/scripts/make_results.py` from the test files in the repository, so anyone can make them again and check them.

<ModelNote />

## Chinese electrical drawings

Five generated A3 sheets that copy what CAD exports look like: two vector sheets, a scanned copy, a sheet with pictures and a sheet whose text was turned into outlines.

<ResultsGallery />

## Numbers

<Evidence />

## A mixed-language manual

Three pages in German, Spanish and French with a table, a picture with text in it and a scanned page. This is the general document path, not the drawing path.

<script setup>
import data from './results/results.json'
</script>

<div class="lg-grid">
  <Compare v-for="p in data.manual.pages" :key="p.page" :before="p.before" :after="p.after" :alt="'Manual page ' + p.page" :label="'Manual page ' + p.page" />
</div>

## Make them yourself

```bash
pip install -e ".[dev]" ./native

# with the stand-in model the tests use (fixed answers, no GPU or model needed)
python docs/scripts/make_results.py

# with your own model
python docs/scripts/make_results.py --api-base http://localhost:11434/v1 \
  --model qwen2.5:7b-instruct --label "Qwen2.5 7B Instruct (Ollama)"

# with a CPU-only llama.cpp server, as on this page: one request at a time, long timeout
python docs/scripts/make_results.py --api-base http://127.0.0.1:8080/v1 \
  --model qwen2.5-7b-instruct --concurrency 1 --timeout 1500 \
  --label "Qwen2.5 7B Instruct (Q4_K_M, CPU only)" --note "What it got wrong …"

# Rust scanner against the Python one
python docs/scripts/bench.py --pages 300
```

The first command writes the pictures to `docs/public/results/` and the numbers to `docs/results/results.json`; the site reads both. With `--api-base` the note at the top of this page names the model instead of the stand-in, and `--note` adds your own words to it.
