# Scans and pictures (OCR)

Layglot reads text that is not in the PDF's text layer with [Tesseract](https://github.com/tesseract-ocr/tesseract):

- **Scanned pages**: pages that are only an image.
- **Pictures on normal pages**: nameplates, warning signs, photos, diagrams pasted as images.
- **CAD text turned into outlines**: text drawn as shapes, which has no text layer.

<Compare before="/results/closeup4-before.webp" after="/results/closeup4-after.webp" alt="Title block on a scanned sheet" label="Title block on the scanned copy: Chinese read by OCR, painted over and replaced; codes keep the scan's own ink." />

## How it is replaced

Chinese labels are painted over with the colour sampled around them and replaced with English. The English and the codes next to them keep the picture's own ink, so an OCR misread can never change a part number. Notes are read again line by line so each one is translated as a whole sentence. Labels OCR cannot read with enough confidence stay in Chinese rather than being guessed.

## Settings

| Option | Variable | |
| --- | --- | --- |
| `--ocr auto` | `LAYGLOT_OCR=auto` | Scanned pages and pictures (default) |
| `--ocr force` | `LAYGLOT_OCR=force` | OCR every page, also ones with a text layer |
| `--ocr off` | `LAYGLOT_OCR=off` | Skip OCR |
| `--ocr-langs chi_sim+eng` | `LAYGLOT_OCR_LANGS` | Tesseract languages; `auto` picks them from the script found |

`--source zh` makes scans and pictures read as Chinese straight away, which is faster and more reliable on drawings than detecting the script first.

## Language packs

```bash
# Debian / Ubuntu: Chinese drawings
sudo apt install tesseract-ocr tesseract-ocr-osd tesseract-ocr-chi-sim tesseract-ocr-chi-sim-vert
# macOS
brew install tesseract tesseract-lang
```

`layglot doctor` lists the languages it found. The Docker image installs the common ones; see [Docker](./docker).
