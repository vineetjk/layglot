# HTTP API

The web client and `layglot translate --server` use this API, and so can your own tools. The Rust server and the Python server (`layglot serve`) serve the same API; the Python one also has interactive docs at `/api/docs`.

## Access token

When the server has a token, send it on every call except `/api/health` and `/api/info`:

```
Authorization: Bearer change-me
```

or, where a header cannot be set (an `<img>` tag, `EventSource`), as `?token=change-me`. A wrong or missing token gets `401`.

## Endpoints

| Method | Path | |
| --- | --- | --- |
| `GET` | `/api/health` | `{"ok": true, "version": "0.3.0", ...}` |
| `GET` | `/api/info` | Engine, model, OCR, `token_required`, `max_upload_mb` |
| `POST` | `/api/jobs` | Upload a PDF (`multipart/form-data`, field `file`) |
| `GET` | `/api/jobs/{id}` | The job: status, pages, pages done |
| `DELETE` | `/api/jobs/{id}` | Stop the job |
| `GET` | `/api/jobs/{id}/events` | Progress as Server-Sent Events |
| `GET` | `/api/jobs/{id}/pages/{n}/original.png` | Preview of page `n` before |
| `GET` | `/api/jobs/{id}/pages/{n}/translated.png` | Preview of page `n` after, once done |
| `GET` | `/api/jobs/{id}/result.pdf` | The translated PDF, once the job is done (`409` before) |

## Uploading

```bash
curl -H "Authorization: Bearer change-me" -F file=@panel.pdf http://10.0.0.5:8000/api/jobs
```

```json
{"id": "3f9c…", "filename": "panel.pdf", "status": "queued", "pages": 12, "pages_done": 0, "error": null, "created": 1734530000.0}
```

`413` means the file is larger than `LAYGLOT_MAX_UPLOAD_MB`, `415` that it is not a PDF, `422` that the PDF could not be read.

Job status is one of `queued`, `running`, `done`, `error`, `cancelled`.

## Events

`GET /api/jobs/{id}/events` streams one JSON object per event. Connecting later replays every event from the start, so a client can join at any time.

| `type` | Fields | |
| --- | --- | --- |
| `queued` | `pages`, `filename` | Accepted, previews of the original are ready |
| `start` | `pages`, `selected`, `translator` | The engine started |
| `page_start` | `page`, `position`, `count` | |
| `page_analyzed` | `page`, `blocks`, `ocr_blocks`, `scanned` | Labels found on the page |
| `page_progress` | `page`, `done`, `total` | Translations coming back |
| `page_done` | `page`, `blocks`, `ocr_blocks`, `seconds`, `segments` | The translated preview is ready; `segments` lists each label with its translation |
| `warning` | `message` | E.g. a missing OCR language |
| `page_error` | `page`, `message` | One page could not be read; the rest go on |
| `done` | statistics | The result PDF is ready |
| `error` | `message` | The job failed |
| `cancelled` | | The job was stopped |

```bash
curl -N "http://10.0.0.5:8000/api/jobs/3f9c…/events?token=change-me"
```
