"""The documentation tells the truth: its code runs, its transcript is real, its links exist."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from location_agent import __version__
from location_agent.logging import EventLogger
from location_agent.memory import MemoryStore
from location_agent.session import SessionController

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
REPOSITORY = "https://github.com/ZSturman/Train-of-Thought-Agent"
RAW = "https://raw.githubusercontent.com/ZSturman/Train-of-Thought-Agent/main/"
GUIDES = [
    "README.md",
    "SECURITY.md",
    "docs/SETUP.md",
    "docs/TROUBLESHOOTING.md",
    "docs/api.md",
    "docs/plugins.md",
    "docs/TECHNICAL.md",
    "docs/CONTRIBUTING.md",
    "docs/assets/README.md",
    "examples/README.md",
    "examples/example-adapter/README.md",
]


def anchors(document: Path) -> set[str]:
    """Heading anchors, as GitHub makes them."""
    headings = re.findall(r"^#+ (.+)$", document.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-") for title in headings}


class DocumentationTests(unittest.TestCase):
    def test_readme_python_prints_what_the_readme_shows(self) -> None:
        match = re.search(r"```python\n(.*?)```\s+```text\n(.*?)```", README, re.S)
        assert match is not None
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(
                [sys.executable, "-c", match[1]],
                cwd=folder,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
        self.assertEqual("", done.stderr)
        self.assertEqual(match[2].strip(), done.stdout.strip())

    def test_readme_conversation_is_real(self) -> None:
        shown = re.search(r"```text\n(Brightness .*?)```", README, re.S)
        assert shown is not None
        prompts = r"^(?:Brightness \(0 to 1\), or a command|What is this place called\?|Is that right\? \(yes/no\):?):? "
        typed = [
            re.sub(prompts, "", line)
            for line in shown[1].splitlines()
            if re.match(prompts, line) and not line.startswith("What is this place called? (")
        ]
        answers = iter([*typed, "quit"])

        def type_answer(prompt: str = "") -> str:
            answer = next(answers)
            print(prompt + answer)
            return answer

        screen = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(screen):
            SessionController(
                store=MemoryStore(Path(folder) / "memory.json"),
                event_logger=EventLogger(None),
                input_func=type_answer,
            ).run()
        self.assertIn(shown[1].strip(), screen.getvalue())

    def test_links_between_documents_work(self) -> None:
        for name in GUIDES:
            document = ROOT / name
            text = document.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^)\s]+)\)", text):
                target = link
                base = document.parent
                for prefix in (f"{REPOSITORY}/blob/main/", f"{REPOSITORY}/tree/main/", RAW):
                    if link.startswith(prefix):
                        target, base = link.removeprefix(prefix), ROOT
                if target.startswith("http"):
                    continue
                with self.subTest(document=name, link=link):
                    path, _, anchor = target.partition("#")
                    resolved = (base / path).resolve() if path else document
                    self.assertTrue(resolved.exists())
                    if anchor:
                        page = resolved / "README.md" if resolved.is_dir() else resolved
                        self.assertIn(anchor, anchors(page))

    def test_web_service_description_is_current(self) -> None:
        try:
            from location_agent.api import app
        except ImportError:
            self.skipTest("the web service needs the 'api' extra")
        written = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
        self.assertEqual(__version__, written["info"]["version"])
        self.assertEqual(set(app.openapi()["paths"]), set(written["paths"]))

    def test_changelog_describes_this_version(self) -> None:
        self.assertIn(f"## {__version__} ", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
