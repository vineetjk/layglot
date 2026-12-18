# Chinese electrical drawings

Layglot's main use is long sets of electrical schematics from Chinese suppliers, where Chinese labels and English codes are mixed on every sheet.

```bash
layglot translate panel-drawings.pdf --source zh
layglot translate panel-drawings.pdf --glossary electrical,my-terms.csv
```

<Compare before="/results/closeup2-before.webp" after="/results/closeup2-after.webp" alt="Control circuit labels" label="Control circuit labels on a vector sheet. The English labels, designators and ratings are the original objects." />

## What it does

- **Replaces only the Chinese.** On a vector page each label is found by its own drawing operators, and only the operators that paint Chinese are removed. `QF1`, `NXB-63 3P C32`, `AC380V`, `XT1-3`, `24VDC` and any English text are the original PDF objects, untouched. Inside a label, codes and values are masked before translation and put back unchanged.
- **Keeps each label in its box.** The English gets the room around the label up to the next wire, text or table rule. It is shrunk, wrapped and, when it still does not fit, shortened with standard abbreviations (`Pwr distr. diagram`) and then by the model.
- **Rotated and vertical text** on vector pages (labels along a wire, vertical cabinet names) is translated and drawn in the same direction.
- **Title blocks, parts lists and tables** are read cell by cell; a table rule is never crossed.
- **Scanned sheets, nameplates, warning signs and CAD text turned into outlines** are read with OCR. See [Scans and pictures](./ocr).
- **Same term, same English.** The [glossary](./glossary) is used for whole labels and given to the model as hints for the rest.

## Layout modes

| `--layout` | |
| --- | --- |
| `auto` (default) | Decides per page: a page with many wires and table rules (40 or more) is a drawing |
| `drawing` | Every label stays its own block; nothing is joined |
| `document` | Lines are joined into paragraphs, for manuals and reports |

## Long sets

- Repeated labels (the same terminal name on 200 sheets) are translated once and cached between runs.
- Requests to the model run in parallel.
- Pages are processed in chunks, so memory stays flat on long files.
- The Rust scanner reads heavy CAD content streams about twice as fast as the Python one; see [The Rust parts](/reference/rust).

Vector sheets take a fraction of a second each before the model; scanned sheets take a few seconds each for OCR.

## Checking the output

The output has a real English text layer. To check that no Chinese is left in it:

```bash
python -c "import pypdf,re,sys; r=pypdf.PdfReader(sys.argv[1]); print([i+1 for i,p in enumerate(r.pages) if re.search(r'[\u4e00-\u9fff]', p.extract_text() or '')])" panel-drawings.en.pdf
```

An empty list means every sheet's text layer is English. Chinese inside pictures is not counted by this check; see [Current limits](./limits).
