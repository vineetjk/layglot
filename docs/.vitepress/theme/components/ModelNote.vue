<script setup lang="ts">
import data from '../../../results/results.json'
</script>

<template>
  <p v-if="data.model.stand_in" class="lg-note">
    <strong>Read this first.</strong> The model answers in these pictures come from the stand-in model the tests
    use: it returns fixed English for these sample files. They show what Layglot does to the page (what is
    replaced, what is kept, how text is fitted and read by OCR), not how well a model translates.
    Labels marked <em>glossary</em> are Layglot's own output with no model involved.
    To publish real model output, run <code>docs/scripts/make_results.py</code> against your model.
  </p>
  <p v-else class="lg-note">
    Translations by <strong>{{ data.model.name }}</strong>, generated {{ data.generated }} with Layglot {{ data.layglot }}.
    Labels marked <em>glossary</em> come from Layglot's built-in glossary with no model involved.
    <template v-if="data.model.note"><br>{{ data.model.note }}</template>
  </p>
</template>
