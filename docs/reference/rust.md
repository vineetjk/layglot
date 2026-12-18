# The Rust parts

Layglot has two pieces written in Rust.

## The content-stream scanner (`native/`)

PDF content streams from CAD tools can be tens of megabytes per sheet, and reading them byte by byte is the one part of the work Python is slow at. The scanner, a Python extension built with [PyO3](https://pyo3.rs) and [maturin](https://www.maturin.rs):

- tokenises each content stream and follows the graphics and text state to find where every text operator lands, which Form XObjects are drawn where, and every table rule and wire;
- decodes ASCII85-encoded streams, which some drawing tools produce and which Python's decoder handles slowly.

It returns exactly the same results as the Python scanner; the tests compare the two, also on damaged streams. Layglot falls back to Python when the extension is not installed, and `LAYGLOT_NATIVE=0` turns it off.

<Evidence />

```bash
pip install ./native     # needs a Rust toolchain
layglot doctor           # "Fast scanner (Rust): installed"
python docs/scripts/bench.py --pages 300
```

Release builds publish wheels for Linux (x86-64, ARM64), macOS (universal) and Windows (x64).

## The server (`server/`)

`layglot-server` is an [axum](https://github.com/tokio-rs/axum) server on [tokio](https://tokio.rs). It does the work around a translation: streaming uploads to disk with a size limit, the job queue, Server-Sent Events with replay, the access token (compared in constant time), previews, downloads, clean-up, and the web client, which is built into the binary. The engine runs as a child process per document. See [How it works](./architecture#server) and [Server](/guide/server).

```bash
cargo build --release --manifest-path server/Cargo.toml
cargo test --manifest-path server/Cargo.toml
```
