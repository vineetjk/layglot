<script setup lang="ts">
const stages = [
  {
    name: 'Done', tag: 'teal', items: [
      'PDF in any language to English, layout kept',
      'Scanned pages and text inside pictures (OCR)',
      'Chinese electrical drawings: only the Chinese is replaced, codes untouched',
      'Built-in electrical glossary and your own CSV glossaries',
      'Rust content-stream scanner (about 2× faster reading of long drawing sets)',
      'Rust network server, web client with live preview, CLI, Docker',
      'CI for every push, release builds, this documentation site',
      'Real model results on this site from a small 7B model on a CPU',
    ],
  },
  {
    name: 'Next', tag: '', items: [
      'Results from a large model on a GPU, side by side with the 7B',
      'Sideways, vertical and very small Chinese labels on scanned sheets',
      'Short labels inside pictures that OCR misses today',
      'Review mode: accept or fix each label before the PDF is written',
      'Word, Excel and PowerPoint files',
    ],
  },
  {
    name: 'Later', tag: 'amber', items: [
      'Target languages other than English',
      'DXF and DWG drawings, not only their PDF exports',
      'Batch folders and a watch folder on the server',
      'Users and per-team glossaries on the server',
      'Optional desktop app that bundles the server',
    ],
  },
]
</script>

<template>
  <div class="lg-grid roadmap">
    <div v-for="s in stages" :key="s.name" class="lg-card">
      <span :class="['lg-tag', s.tag]">{{ s.name }}</span>
      <ul>
        <li v-for="i in s.items" :key="i">{{ i }}</li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.roadmap ul { margin: 10px 0 0; padding-left: 18px; font-size: 14px; color: var(--vp-c-text-2); line-height: 1.6; }
</style>
