"""The examples run, and print what their guide says they print."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "examples" / "README.md"


class ExampleTests(unittest.TestCase):
    def test_every_command_in_the_guide_prints_what_the_guide_shows(self) -> None:
        sessions = re.findall(r"```console\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.S)
        self.assertGreaterEqual(len(sessions), 3)
        has_pillow = importlib.util.find_spec("PIL") is not None
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(ROOT / "examples", Path(folder) / "examples")
            shutil.copytree(ROOT / "media" / "core_images", Path(folder) / "media" / "core_images")
            environment = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            for step in re.split(r"^\$ ", "".join(sessions), flags=re.M)[1:]:
                command, _, expected = step.partition("\n")
                if command.startswith("pip ") or ("photo" in command and not has_pillow):
                    continue
                with self.subTest(command):
                    program, *arguments = command.split()
                    self.assertEqual("python", program)
                    done = subprocess.run(
                        [sys.executable, *arguments],
                        cwd=folder,
                        env=environment,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                    )
                    self.assertEqual(expected.strip(), (done.stdout + done.stderr).strip())
