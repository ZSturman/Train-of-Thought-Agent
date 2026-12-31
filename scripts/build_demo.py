"""Build the public browser demo into ``build/demo``.

The demo is the page that ``tot ui`` serves, plus the package itself, which
runs inside the visitor's browser through Pyodide. There is no server, no
account and no hosting cost beyond static files. Requires ``pip install build``.

    python scripts/build_demo.py
    python -m http.server --directory build/demo
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "location_agent" / "ui" / "static"
OUTPUT = ROOT / "build" / "demo"
PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
SITE = "https://zsturman.github.io/Train-of-Thought-Agent/"
DESCRIPTION = (
    "Teach a small agent to recognize places by how bright they are, correct it "
    "when it is wrong, and see everything it remembers. Runs in your browser."
)
# The page may load its own files and Pyodide from its CDN, and nothing else.
POLICY = (
    "default-src 'none'; script-src 'self' https://cdn.jsdelivr.net 'wasm-unsafe-eval'; "
    "style-src 'self'; img-src 'self' blob:; connect-src 'self' https://cdn.jsdelivr.net; "
    "base-uri 'none'; form-action 'none'"
)


def build() -> Path:
    shutil.rmtree(OUTPUT, ignore_errors=True)
    shutil.copytree(STATIC, OUTPUT)
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(OUTPUT), str(ROOT)],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    (wheel,) = OUTPUT.glob("*.whl")
    config = {"engine": "browser", "pyodide": PYODIDE, "wheel": wheel.name}
    (OUTPUT / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    page = OUTPUT / "index.html"
    head = f"""<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<link rel="canonical" href="{SITE}">
<meta property="og:type" content="website">
<meta property="og:title" content="Train of Thought Agent">
<meta property="og:description" content="{DESCRIPTION}">
<meta property="og:url" content="{SITE}">
<title>"""
    html = page.read_text(encoding="utf-8")
    if html.count("<title>") != 1:
        raise SystemExit("index.html must contain exactly one <title>")
    page.write_text(html.replace("<title>", head), encoding="utf-8")
    return OUTPUT


if __name__ == "__main__":
    print(f"Demo built in {build()}")
