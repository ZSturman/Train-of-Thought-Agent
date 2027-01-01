"""The ``tot`` command as a newcomer meets it."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from location_agent import __version__
from location_agent.cli import MEMORY_FILE, main, memory_folder


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.memory = self.root / "memory"

    def run_main(self, *argv: str, typed: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            mock.patch("sys.stdin", io.StringIO(typed)),
        ):
            code = main([*argv, "--memory", str(self.memory)])
        return code, out.getvalue(), err.getvalue()

    def test_a_first_conversation(self) -> None:
        code, out, _ = self.run_main(typed="0.25\nkitchen\n0.26\nyes\nquit\n")
        self.assertEqual(0, code)
        self.assertIn("kitchen", out)
        saved = json.loads((self.memory / MEMORY_FILE).read_text(encoding="utf-8"))
        self.assertEqual(1, len(saved["location_models"]))

    def test_reset_forgets_and_keeps_a_backup(self) -> None:
        self.run_main(typed="0.25\nkitchen\nquit\n")
        code, out, _ = self.run_main("--reset")
        self.assertEqual(0, code)
        self.assertIn("1 location model(s) removed", out)
        self.assertEqual(1, len(list(self.memory.glob("location_memory.backup-*.json"))))

    def test_damaged_memory_is_explained_and_recoverable(self) -> None:
        for content in ("{oops", '{"schema_version": 1e999}', "[" * 200_000):
            with self.subTest(content=content[:30]):
                self._check_damaged_memory(content)

    def _check_damaged_memory(self, content: str) -> None:
        shutil.rmtree(self.memory, ignore_errors=True)
        self.memory.mkdir()
        damaged = self.memory / MEMORY_FILE
        damaged.write_text(content, encoding="utf-8")

        code, _, err = self.run_main(typed="quit\n")
        self.assertEqual(1, code)
        self.assertIn("damaged", err)
        self.assertIn("--reset", err)
        self.assertEqual(content, damaged.read_text(encoding="utf-8"))

        code, out, _ = self.run_main("--reset")
        self.assertEqual(0, code)
        (backup,) = self.memory.glob("location_memory.backup-*.json")
        self.assertIn(str(backup), out)
        self.assertEqual(content, backup.read_text(encoding="utf-8"))
        self.assertEqual(0, self.run_main(typed="quit\n")[0])

    def test_ui_command_passes_its_options(self) -> None:
        with mock.patch("location_agent.ui.server.serve") as serve:
            self.assertEqual(0, self.run_main("ui", "--port", "9001", "--no-browser")[0])
        serve.assert_called_once_with(self.memory, port=9001, open_browser=False)

    def test_demo_shows_the_whole_loop_and_saves_nothing(self) -> None:
        code, out, _ = self.run_main("demo")
        self.assertEqual(0, code)
        for text in ("0.28 looks like the kitchen", "no, that is the hallway", "I don't know 0.9"):
            self.assertIn(text, out)
        self.assertFalse(self.memory.exists())

    def test_memory_folder_order(self) -> None:
        home, project = self.root / "home", self.root / "project"
        (project / "runtime").mkdir(parents=True)
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(project)
        with (
            mock.patch.dict(os.environ, {"TOT_HOME": ""}),
            mock.patch.object(Path, "home", return_value=home),
        ):
            self.assertEqual(home / ".tot-agent", memory_folder())
            (project / "runtime" / MEMORY_FILE).write_text("{}", encoding="utf-8")
            self.assertEqual(project / "runtime", memory_folder())
            os.environ["TOT_HOME"] = str(self.root / "chosen")
            self.assertEqual(self.root / "chosen", memory_folder())
            self.assertEqual(Path("explicit"), memory_folder("explicit"))

    def test_module_entry_point(self) -> None:
        done = subprocess.run(
            [sys.executable, "-m", "location_agent", "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(f"tot-agent {__version__}", done.stdout.strip())
