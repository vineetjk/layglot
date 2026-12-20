<script setup lang="ts">
import data from '../../../results/results.json'
import bench from '../../../results/bench.json'

const d = data.drawings
const keptAll = d.kept.every((k: any) => k.before === k.after)
const left = d.sheets.reduce((n: number, s: any) => n + s.chinese_left_in_text_layer, 0)
</script>

<template>
  <div class="lg-grid">
    <div class="lg-card">
      <div class="lg-num">{{ d.stats.blocks }} <small>labels</small></div>
      <h3>translated on 5 sheets</h3>
      <p>{{ d.stats.glossary }} straight from the built-in electrical glossary, {{ d.stats.model }} sent to the model,
        {{ d.stats.ocr_blocks }} read from scans and pictures by OCR.</p>
    </div>
    <div class="lg-card">
      <div class="lg-num">{{ d.stats.kept }} <small>labels</small></div>
      <h3>left exactly as they were</h3>
      <p>English text, part numbers, ratings, net names and designators stay the original PDF objects.
        <template v-if="keptAll">All {{ d.kept.length }} codes checked (QF1, NXB-63 3P C32, AC380V …) appear the same number of times before and after.</template></p>
    </div>
    <div class="lg-card">
      <div class="lg-num">{{ left }} <small>Chinese characters</small></div>
      <h3>left in the text layer</h3>
      <p>Checked on every sheet of the output. Chinese inside pictures, and on the scanned sheet (which has no text layer), is not counted here; see the known gaps on the Results page.</p>
    </div>
    <div class="lg-card">
      <div class="lg-num">{{ bench.speedup }}× <small>faster</small></div>
      <h3>with the Rust scanner</h3>
      <p>{{ bench.pages }} generated A3 sheets ({{ bench.megabytes }} MB), model and OCR left out:
        {{ bench.python.seconds }} s with the Python scanner, {{ bench.rust.seconds }} s with Rust, on {{ bench.cpu }} CPU cores.</p>
    </div>
  </div>
  <p class="src">
    Measured {{ data.generated }} with Layglot {{ data.layglot }} on the generated test drawings in
    <code>tests/make_schematics.py</code>. Reproduce with <code>docs/scripts/make_results.py</code> and
    <code>docs/scripts/bench.py</code>. Every push also runs the test suite in CI, which checks the same things.
  </p>
</template>

<style scoped>
.src { font-size: 13px; color: var(--vp-c-text-2); margin-top: 14px; }
</style>
