<script setup lang="ts">
import { ref } from 'vue'
import { withBase } from 'vitepress'

const props = defineProps<{ before: string; after: string; alt?: string; label?: string }>()
const pos = ref(50)
</script>

<template>
  <figure class="cmp">
    <div class="frame" :style="{ '--pos': pos + '%' }">
      <img class="after" :src="withBase(props.after)" :alt="(props.alt || 'Page') + ', translated'" loading="lazy" />
      <img class="before" :src="withBase(props.before)" :alt="(props.alt || 'Page') + ', original'" loading="lazy" />
      <div class="line" aria-hidden="true"><span>⇆</span></div>
      <span class="tag left">Original</span>
      <span class="tag right">Layglot</span>
      <input v-model.number="pos" type="range" min="0" max="100" step="0.5" aria-label="Move to compare the original and the translation" />
    </div>
    <figcaption v-if="props.label">{{ props.label }}</figcaption>
  </figure>
</template>

<style scoped>
.cmp { margin: 0; }
.frame { position: relative; overflow: hidden; border: 1px solid var(--vp-c-divider); border-radius: 10px; background: #fff; user-select: none; }
.frame img { display: block; width: 100%; height: auto; }
.frame .before { position: absolute; inset: 0; clip-path: inset(0 calc(100% - var(--pos)) 0 0); }
.line { position: absolute; top: 0; bottom: 0; left: var(--pos); width: 2px; background: var(--vp-c-brand-1); transform: translateX(-1px); pointer-events: none; }
.line span { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); background: var(--vp-c-brand-1); color: #fff; border-radius: 999px; width: 30px; height: 30px; display: grid; place-items: center; font-size: 15px; box-shadow: 0 2px 8px rgba(0,0,0,.25); }
.tag { position: absolute; top: 10px; font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 6px; background: rgba(17, 24, 39, .72); color: #fff; pointer-events: none; }
.tag.left { left: 10px; }
.tag.right { right: 10px; background: rgba(15, 118, 110, .85); }
input[type=range] { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: ew-resize; margin: 0; }
figcaption { font-size: 13px; color: var(--vp-c-text-2); margin-top: 8px; line-height: 1.5; }
</style>
