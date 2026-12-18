import { defineConfig } from 'vitepress'

const repo = 'https://github.com/vineetjk/layglot'

export default defineConfig({
  title: 'Layglot',
  description: 'Self-hosted document translation that keeps the layout. Built for Chinese electrical drawings.',
  // Served from GitHub Pages at https://vineetjk.github.io/layglot/
  base: '/layglot/',
  cleanUrls: true,
  lastUpdated: true,
  srcExclude: ['scripts/**', 'README.md'],
  head: [
    ['link', { rel: 'icon', type: 'image/svg+xml', href: '/layglot/logo-mark.svg' }],
    ['meta', { name: 'theme-color', content: '#312E81' }],
    ['meta', { property: 'og:title', content: 'Layglot: translate documents, keep the layout' }],
    ['meta', { property: 'og:description', content: 'Self-hosted, in-place PDF translation into English with your own model. Built for Chinese electrical drawings.' }],
  ],
  themeConfig: {
    logo: '/logo-mark.svg',
    nav: [
      { text: 'Guide', link: '/guide/', activeMatch: '/guide/' },
      { text: 'Reference', link: '/reference/configuration', activeMatch: '/reference/' },
      { text: 'Results', link: '/results' },
      { text: 'Roadmap', link: '/roadmap' },
      {
        text: '0.3.0',
        items: [
          { text: 'Releases', link: `${repo}/releases` },
          { text: 'Changelog', link: `${repo}/commits/main` },
        ],
      },
    ],
    sidebar: {
      '/guide/': [
        {
          text: 'Introduction',
          items: [
            { text: 'What is Layglot?', link: '/guide/' },
            { text: 'Quick start', link: '/guide/quick-start' },
          ],
        },
        {
          text: 'Running it',
          items: [
            { text: 'Docker', link: '/guide/docker' },
            { text: 'Server (Rust)', link: '/guide/server' },
            { text: 'Web client', link: '/guide/web-client' },
            { text: 'CLI', link: '/guide/cli' },
            { text: 'Choosing a model', link: '/guide/models' },
          ],
        },
        {
          text: 'Translating drawings',
          items: [
            { text: 'Chinese electrical drawings', link: '/guide/drawings' },
            { text: 'Glossaries', link: '/guide/glossary' },
            { text: 'Scans and pictures (OCR)', link: '/guide/ocr' },
            { text: 'Current limits', link: '/guide/limits' },
          ],
        },
      ],
      '/reference/': [
        {
          text: 'Reference',
          items: [
            { text: 'Configuration', link: '/reference/configuration' },
            { text: 'HTTP API', link: '/reference/api' },
            { text: 'How it works', link: '/reference/architecture' },
            { text: 'The Rust parts', link: '/reference/rust' },
            { text: 'Development and CI', link: '/reference/development' },
          ],
        },
      ],
    },
    socialLinks: [{ icon: 'github', link: repo }],
    search: { provider: 'local' },
    editLink: { pattern: `${repo}/edit/main/docs/:path`, text: 'Edit this page on GitHub' },
    outline: { level: [2, 3] },
    footer: {
      message: 'Code released under the Apache License 2.0. The Layglot name and logo are covered by TRADEMARKS.md.',
      copyright: 'Layglot contributors',
    },
  },
})
