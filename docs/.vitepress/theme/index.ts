import DefaultTheme from 'vitepress/theme'
import type { Theme } from 'vitepress'
import Compare from './components/Compare.vue'
import ResultsGallery from './components/ResultsGallery.vue'
import Evidence from './components/Evidence.vue'
import Roadmap from './components/Roadmap.vue'
import ModelNote from './components/ModelNote.vue'
import './custom.css'

export default {
  extends: DefaultTheme,
  enhanceApp({ app }) {
    app.component('Compare', Compare)
    app.component('ResultsGallery', ResultsGallery)
    app.component('Evidence', Evidence)
    app.component('Roadmap', Roadmap)
    app.component('ModelNote', ModelNote)
  },
} satisfies Theme
