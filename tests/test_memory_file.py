"""The memory file must survive damage, version changes, and failed writes."""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from location_agent import Agent, MemoryFileError, MemoryStore
from location_agent.models import NormalizedObservation


class MemoryFileTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.path = self.folder / "location_memory.json"

    def _teach(self) -> None:
        MemoryStore(self.path).learn_location(NormalizedObservation.parse("0.25"), "kitchen")

    def _backups(self) -> list[Path]:
        return sorted(self.folder.glob("location_memory.backup-*.json"))

    def test_damaged_files_are_reported_and_left_alone(self) -> None:
        self._teach()
        good = json.loads(self.path.read_text(encoding="utf-8"))
        nameless = json.loads(json.dumps(good))
        nameless["label_nodes"] = {}
        half_place = json.loads(json.dumps(good))
        next(iter(half_place["location_models"].values())).pop("spread")
        for content in (
            '{"a": ',
            "[]",
            '"text"',
            '{"schema_version": "seven"}',
            '{"schema_version": 1e999}',
            "[" * 200_000,
            '{"schema_version": 7, "location_models": []}',
            json.dumps(nameless),
            json.dumps(half_place),
        ):
            with self.subTest(content=content[:40]):
                self.path.write_text(content, encoding="utf-8")
                with self.assertRaises(MemoryFileError) as caught:
                    MemoryStore(self.path)
                self.assertIn("damaged", str(caught.exception))
                self.assertEqual(self.path, caught.exception.path)
                self.assertEqual(content, self.path.read_text(encoding="utf-8"))

    def test_invalid_numeric_memory_is_reported_without_rewriting(self) -> None:
        self._teach()
        good = json.loads(self.path.read_text(encoding="utf-8"))
        for section, field, invalid, message in (
            ("confidence_policy", "tolerance", "broken", "confidence setting tolerance"),
            ("confidence_policy", "guess_threshold", "NaN", "confidence setting guess_threshold"),
            (
                "confidence_policy",
                "outlier_factor",
                "Infinity",
                "confidence setting outlier_factor",
            ),
            ("location_models", "prototype", 1.5, "brightness outside 0 to 1"),
            ("location_models", "observation_values", ["NaN"], "brightness outside 0 to 1"),
            ("location_models", "spread", "Infinity", "non-finite spread"),
        ):
            with self.subTest(field=field):
                damaged = copy.deepcopy(good)
                target = damaged[section]
                if section == "location_models":
                    target = next(iter(target.values()))
                target[field] = invalid
                content = json.dumps(damaged).encode("utf-8")
                self.path.write_bytes(content)

                with self.assertRaisesRegex(MemoryFileError, message):
                    MemoryStore(self.path)
                self.assertEqual(content, self.path.read_bytes())
                self.assertEqual([], self._backups())

    def test_binary_file_is_reported(self) -> None:
        self.path.write_bytes(b"\xff\xfe\x00\x9f")
        with self.assertRaises(MemoryFileError):
            MemoryStore(self.path)

    def test_memory_from_a_newer_version_is_not_overwritten(self) -> None:
        content = '{"schema_version": 99, "future": true}'
        self.path.write_text(content, encoding="utf-8")
        with self.assertRaises(MemoryFileError) as caught:
            MemoryStore(self.path)
        self.assertIn("newer version", str(caught.exception))
        self.assertEqual(content, self.path.read_text(encoding="utf-8"))

    def test_opening_a_current_file_does_not_rewrite_it(self) -> None:
        self._teach()
        before = self.path.stat().st_mtime_ns, self.path.stat().st_ino
        MemoryStore(self.path)
        self.assertEqual(before, (self.path.stat().st_mtime_ns, self.path.stat().st_ino))
        self.assertEqual([], self._backups())

    def test_migrating_an_old_file_keeps_the_original(self) -> None:
        self._teach()
        old = json.loads(self.path.read_text(encoding="utf-8"))
        old["schema_version"] = 6
        del old["observation_bundles"]
        content = json.dumps(old)
        self.path.write_text(content, encoding="utf-8")

        self.assertEqual("kitchen", MemoryStore(self.path).inspect_models()[0]["canonical_name"])
        self.assertEqual([content], [b.read_text(encoding="utf-8") for b in self._backups()])

    def test_reset_keeps_a_backup_each_time(self) -> None:
        self._teach()
        MemoryStore(self.path).reset_memory()
        self._teach()
        MemoryStore(self.path).reset_memory()
        MemoryStore(self.path).reset_memory()
        self.assertEqual(2, len(self._backups()))
        self.assertIn("kitchen", self._backups()[0].read_text(encoding="utf-8"))

    def test_failed_save_leaves_the_last_good_file_and_state(self) -> None:
        agent = Agent(runtime_dir=self.folder)
        agent.learn_scalar(0.25, "kitchen")
        with (
            mock.patch("location_agent.memory.os.replace", side_effect=OSError(28, "Disk full")),
            self.assertRaises(MemoryFileError) as caught,
        ):
            agent.learn_scalar(0.9, "beach")
        self.assertIn("Disk full", str(caught.exception))
        self.assertEqual([], list(self.folder.glob(".*.tmp")))
        names = [place["canonical_name"] for place in agent.inspect()["locations"]]
        self.assertEqual(["kitchen"], names)

    @unittest.skipIf(
        sys.platform == "win32" or getattr(os, "geteuid", lambda: 1)() == 0,
        "needs POSIX permissions and a normal user",
    )
    def test_unwritable_folder_is_reported(self) -> None:
        self.folder.chmod(0o555)
        self.addCleanup(self.folder.chmod, 0o755)
        with self.assertRaises(MemoryFileError):
            Agent(runtime_dir=self.folder / "new")


if __name__ == "__main__":
    unittest.main()
