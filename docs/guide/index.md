# What is Layglot?

Layglot translates PDF documents into English **in place**: the result has the same pages, the same tables, the same pictures and the same drawing, with the English where the original text was. It runs on your own machine or server and uses any model that speaks the OpenAI chat API.

It was built first for one hard case: **long sets of electrical schematics from Chinese suppliers**, where Chinese labels, English text, part numbers, ratings and net names are mixed on every sheet. On those, Layglot replaces only the Chinese and leaves every other object on the page exactly as it was.

## The parts

| Part | What it is | Where |
| --- | --- | --- |
| **Engine** | Python package that reads the PDF, runs OCR, calls the model and rebuilds the pages | `src/layglot/` |
| **Rust scanner** | Reads PDF content streams quickly; optional, the engine falls back to Python | `native/` |
| **Server** | Rust (axum) server that hosts the web client and the HTTP API and runs the engine for each document | `server/` |
| **Web client** | Drop a PDF, watch each page turn into English, download the result | `src/layglot/web/` |
| **CLI** | `layglot translate` here or against a server on the network | `src/layglot/cli.py` |

```
 Browser / CLI ──HTTP──► layglot-server (Rust) ──► python -m layglot worker run ──► your model
                          uploads, queue, events,     one process per document      (OpenAI API)
                          token, clean-up
```

## When to use it

- You receive drawings, manuals or datasheets in Chinese (or another language) and need English copies that look like the original.
- Documents must stay inside your network: the only thing that leaves the machine is text sent to the model you choose.
- You want the same term translated the same way across hundreds of sheets.

## When not to

- You need a target language other than English today. Other targets work but are not tested yet; see the [roadmap](/roadmap).
- Your files are Word, Excel or PowerPoint. Export them to PDF for now.

Next: [Quick start](./quick-start).
