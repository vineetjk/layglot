<script setup lang="ts">
import { computed, ref } from 'vue'
import data from '../../../results/results.json'

const props = withDefaults(defineProps<{ compact?: boolean }>(), { compact: false })
const sheets = data.drawings.sheets
const current = ref(0)
const sheet = computed(() => sheets[current.value])
const closeups = computed(() => (props.compact ? data.drawings.closeups.filter((c: any) => !c.gap).slice(0, 2) : data.drawings.closeups))
const examples = computed(() => {
  const seen = new Set<string>()
  return data.drawings.examples.filter((e: any) => {
    if (seen.has(e.source)) return false
    seen.add(e.source)
    return true
  }).slice(0, props.compact ? 10 : 30)
})
</script>

<template>
  <div class="gallery">
    <div class="tabs" role="tablist">
      <button v-for="(s, i) in sheets" :key="s.page" role="tab" :aria-selected="i === current" :class="{ on: i === current }" @click="current = i">
        Sheet {{ s.page }}
      </button>
    </div>
    <Compare :key="sheet.page" :before="sheet.before" :after="sheet.after" :alt="sheet.title"
      :label="`${sheet.title}. ${sheet.about} Drag the handle to compare.`" />

    <h3 class="sub">Close-ups</h3>
    <div class="closeups">
      <div v-for="c in closeups" :key="c.before" class="closeup">
        <Compare :before="c.before" :after="c.after" :alt="c.title" />
        <p><span v-if="c.gap" class="lg-tag amber">Known gap</span> <strong>{{ c.title }}.</strong> {{ c.about }}</p>
      </div>
    </div>

    <h3 class="sub">Labels from these sheets</h3>
    <table class="pairs">
      <thead><tr><th>On the drawing</th><th>Layglot output</th><th>From</th></tr></thead>
      <tbody>
        <tr v-for="e in examples" :key="e.source">
          <td lang="zh">{{ e.source }}</td>
          <td>{{ e.translation }}</td>
          <td><span :class="['lg-tag', e.via === 'glossary' ? 'teal' : '']">{{ e.via === 'glossary' ? 'glossary' : (data.model.stand_in ? 'stand-in model' : 'model') }}</span></td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.tabs button { border: 1px solid var(--vp-c-divider); border-radius: 999px; padding: 4px 14px; font-size: 14px; color: var(--vp-c-text-2); background: var(--vp-c-bg); }
.tabs button.on { background: var(--vp-c-brand-1); border-color: var(--vp-c-brand-1); color: #fff; }
.sub { margin: 32px 0 12px; font-size: 18px; }
.closeups { display: grid; gap: 20px; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); }
.closeup p { font-size: 14px; color: var(--vp-c-text-2); margin: 8px 0 0; line-height: 1.5; }
.pairs { width: 100%; display: table; font-size: 14px; }
.pairs td[lang=zh] { white-space: nowrap; }
</style>
