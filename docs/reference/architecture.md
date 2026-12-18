# How it works

```
PDF ──► read each page ─┬─ text layer ──────────────► blocks ─┐
                        ├─ scanned page ─► OCR ─────► blocks ─┼─► glossary ─► model, in batches ─► draw English in the same boxes ─► PDF
                        └─ pictures ─────► OCR ─────► blocks ─┘
```

## 1. Read

The PDF's content streams are read (by the [Rust scanner](./rust) when installed) to find where every text operator lands, which forms are drawn where, and every wire and table rule. Words are grouped into labels, table cells and, on documents, paragraphs. Pages that are only an image are treated as scans. Pictures on normal pages and text drawn as outlines are read with OCR.

## 2. Translate

- Codes, part numbers, ratings and values inside a label are replaced by placeholders.
- Labels that the glossary covers completely are translated from it; the model is not asked.
- The rest go to the model in batches as a JSON list, with matching glossary terms as hints. Requests run in parallel and every answer is cached.
- The placeholders are put back, so codes come out exactly as they went in.

## 3. Rebuild

- **Vector pages**: only the operators that paint the translated text are removed from the content stream. Everything else (lines, symbols, English text, codes) is the original object.
- **Scans and pictures**: the label is painted over with the colour sampled around it.
- The English is drawn in the same box, in the same direction. It is fitted to the room up to the next wire, text or table rule: shrunk, wrapped, abbreviated, and shortened by the model as a last step.

The output has a real, searchable English text layer.

## Server

```
 Browser / CLI ──HTTP──► layglot-server ──spawn──► python -m layglot worker prepare | run <job folder>
                         (Rust, axum)              (the engine, one process per document)
```

- `POST /api/jobs` streams the upload to `<data>/jobs/<id>/source.pdf` and runs `worker prepare`, which renders the original previews.
- A queue lets `LAYGLOT_WORKERS` documents run at the same time. `worker run` writes the result and the translated previews into the job folder and prints one JSON event per line, which the server stores and streams to clients.
- `DELETE` writes a `cancel` file that the engine checks before each page (and stops the process if it does not end).
- Finished jobs are removed after `LAYGLOT_JOB_TTL_HOURS`.

The engine stays in Python because OCR, rendering and the model calls already run in native libraries or wait on the model; the server, which must stay up and handle many clients, is Rust.
