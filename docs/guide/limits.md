# Current limits

What Layglot does not do yet, so you know before you rely on it. Each of these is on the [roadmap](/roadmap).

- **Sideways, vertical and very small Chinese labels on scanned sheets** are not read yet. On vector pages they are. Short labels inside pictures can be missed by OCR, and labels it cannot read safely stay in Chinese rather than being guessed.

<Compare before="/results/closeup5-before.webp" after="/results/closeup5-after.webp" alt="Pictures with Chinese labels" label="Known gap: two short labels inside pictures (出厂编号, 禁止打开) are still in Chinese." />

- **PDF only.** Word, Excel and PowerPoint files are next. Export them to PDF for now.
- **English is the tested target.** Other targets work through `--target`, but are not tested.
- **The typeface is not kept.** Translated text uses DejaVu Sans.
- **Model quality is yours to choose.** The results on this site come from a small 7B model on a CPU, and show the kind of slips small models make; see [Results](/results). Try your model on a few sheets before a long run.
- **OCR quality depends on the Tesseract language packs installed.**
