# Web client

Open the server's address in a browser (`http://<server>:8000`).

1. Drop a PDF on the page, or click to pick one.
2. The original pages show at once. Each page is replaced by its English version as soon as it is done, so you can start reading before the whole file is finished.
3. Download the translated PDF when it is ready, or stop the job.

If the server asks for a token, the page asks for it once and keeps it in the browser. Jobs and their files are removed from the server after 24 hours (`LAYGLOT_JOB_TTL_HOURS`).

The client is a single page with no build step (`src/layglot/web/`). It talks to the [HTTP API](/reference/api), so anything it does you can also do from your own tools.
