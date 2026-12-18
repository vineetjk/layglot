# Roadmap

Layglot is built in the open. This is the plan as it stands; the order of **Next** can change with what people need most. Ideas and bug reports are welcome on [GitHub issues](https://github.com/vineetjk/layglot/issues).

<Roadmap />

## Releases so far

| Version | What it brought |
| --- | --- |
| 0.1.0 | PDF in any language to English with the layout kept, OCR for scans and pictures, web client with live preview, CLI, Docker |
| 0.2.0 | Chinese electrical drawings: label-by-label replacement, codes kept, electrical glossary, rotated and vertical labels, Rust content-stream scanner |
| 0.3.0 | Rust network server, CI and release builds for every platform, this documentation site with results |

## What "done" means for the next steps

- **Real model results.** This site shows output from a stand-in model today. The next step is to publish the same sheets translated by a small local model (7B) and a large one, side by side, with the time each took.
- **Scanned sheets.** Sideways, vertical and very small Chinese labels on scans are read as well as they are on vector pages, and labels OCR cannot read safely stay in Chinese rather than being guessed.
- **Review mode.** Before the PDF is written you can see each label next to its translation in the web client, fix it, and have the fix go into your glossary.
- **Office files.** Word, Excel and PowerPoint in, the same file type out.
