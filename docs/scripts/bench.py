"""Speed of the page reading and rebuilding work on a long set of drawings.

Builds N generated A3 schematic sheets (tests/make_schematics.py), then translates them
with OCR off and the `echo` backend (no model), once with the Rust scanner and once with
the Python one, in separate processes. What is left is the work Layglot itself does:
reading content streams, finding labels, fitting text and rebuilding pages.

    python docs/scripts/bench.py --pages 300
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

ONE_RUN = r"""
import json, sys, time
from layglot.config import Settings
from layglot.pdf import content
from layglot.pipeline import translate_pdf
from layglot.translators import make_translator
s = Settings(backend="echo", ocr="off", cache=False, source_lang="zh")
t = time.time()
stats = translate_pdf(sys.argv[1], sys.argv[2], s, make_translator(s))
print(json.dumps({"seconds": round(time.time() - t, 1), "native": content.native_available(), "pages": stats["pages"]}))
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=300)
    args = ap.parse_args()
    sys.path.insert(0, str(ROOT / "tests"))
    import make_schematics

    work = Path(tempfile.mkdtemp(prefix="layglot-bench-"))
    src = work / "big.pdf"
    make_schematics.build(src, args.pages)
    size_mb = round(src.stat().st_size / 1e6, 1)
    results = {}
    for name, native in (("rust", "1"), ("python", "0")):
        env = {**os.environ, "LAYGLOT_NATIVE": native}
        out = subprocess.run([sys.executable, "-c", ONE_RUN, str(src), str(work / f"{name}.pdf")],
                             env=env, capture_output=True, text=True, check=True)
        results[name] = json.loads(out.stdout.strip().splitlines()[-1])
    report = {"pages": args.pages, "megabytes": size_mb, "cpu": os.cpu_count(), **results,
              "speedup": round(results["python"]["seconds"] / results["rust"]["seconds"], 1)}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
