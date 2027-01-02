"""The visual version: what the page can ask for, and who may ask."""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from location_agent import Agent, __version__
from location_agent.ui import server as ui_server
from location_agent.ui.service import open_browser_agent, prepare_browser_import, respond

JSON_REQUEST = {"Content-Type": "application/json", "X-ToT-Request": "1"}


class FolderCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)


class ServiceTests(FolderCase):
    def setUp(self) -> None:
        super().setUp()
        self.agent = Agent(runtime_dir=self.folder)

    def ask(self, action: str, **payload: Any) -> dict[str, Any]:
        status, answer = respond(self.agent, action, json.dumps(payload))
        self.assertEqual(200, status, answer)
        reply: dict[str, Any] = json.loads(answer)
        return reply

    def refuse(self, action: str, body: str | None = None, **payload: Any) -> tuple[int, str]:
        status, answer = respond(self.agent, action, json.dumps(payload) if body is None else body)
        self.assertGreaterEqual(status, 400)
        return status, json.loads(answer)["error"]

    def test_teach_look_confirm_and_correct(self) -> None:
        self.assertEqual("unknown", self.ask("look", value=0.36)["result"]["verdict"])
        self.assertTrue(self.ask("teach", value=0.36, name="hallway")["result"]["created"])

        seen = self.ask("look", value=0.38)["result"]
        self.assertEqual("known", seen["verdict"])
        self.assertEqual("hallway", seen["guess"]["name"])

        self.ask("confirm", value=0.38, id=seen["guess"]["id"])
        reply = self.ask("correct", value=0.4, id=seen["guess"]["id"], name="landing")
        self.assertEqual("landing", reply["result"]["name"])
        places = {place["name"]: place for place in reply["memory"]["places"]}
        self.assertEqual([0.36, 0.38], places["hallway"]["examples"])
        self.assertEqual((2, 1), (places["hallway"]["guesses"], places["hallway"]["right"]))
        self.assertEqual([0.4], places["landing"]["examples"])

    def test_losing_the_only_example_is_explained(self) -> None:
        self.ask("teach", value=0.25, name="kitchen")
        guess = self.ask("look", value=0.25)["result"]["guess"]
        reply = self.ask("correct", value=0.25, id=guess["id"], name="hallway")
        self.assertIn("only example of kitchen", reply["result"]["note"])
        kitchen = next(p for p in reply["memory"]["places"] if p["name"] == "kitchen")
        self.assertEqual(([], None), (kitchen["examples"], kitchen["low"]))

    def test_a_far_away_example_is_pointed_out(self) -> None:
        self.ask("teach", value=0.2, name="kitchen")
        self.assertIsNone(self.ask("teach", value=0.24, name="kitchen")["result"]["note"])
        note = self.ask("teach", value=0.9, name="kitchen")["result"]["note"]
        self.assertIn("0.2 to 0.9", note)

    def test_organizing_places(self) -> None:
        self.ask("teach", value=0.2, name="kitchen")
        self.ask("teach", value=0.7, name="house")
        self.ask("put-inside", place="kitchen", container="house")
        self.assertEqual(["house"], self.ask("look", value=0.2)["result"]["inside"])
        self.ask("put-inside", place="kitchen", container="house", remove=True)
        self.assertEqual([], self.ask("look", value=0.2)["result"]["inside"])
        self.ask("rename", place="kitchen", name="galley")
        self.ask("forget", place="house")
        self.assertEqual(["galley"], [p["name"] for p in self.ask("state")["memory"]["places"]])
        self.assertEqual([], self.ask("reset")["memory"]["places"])

    def test_problems_are_explained_and_change_nothing(self) -> None:
        self.ask("teach", value=0.2, name="kitchen")
        self.ask("teach", value=0.7, name="house")
        before = (self.folder / "location_memory.json").read_bytes()
        for status, message, arguments in (
            (404, "unknown action", {"action": "format-disk"}),
            (400, "", {"action": "look", "body": "{nonsense"}),
            (400, "JSON object", {"action": "look", "body": "[1]"}),
            (400, "", {"action": "look", "value": 7}),
            (400, "", {"action": "look", "value": "nan"}),
            (400, "type a name", {"action": "teach", "value": 0.4, "name": "  "}),
            (400, "type a name", {"action": "teach", "value": 0.4, "name": 5}),
            (400, "80 characters", {"action": "teach", "value": 0.4, "name": "x" * 81}),
            (404, "no longer in memory", {"action": "confirm", "value": 0.4, "id": "loc-gone"}),
            (400, "already", {"action": "rename", "place": "house", "name": "kitchen"}),
            (400, "not found", {"action": "forget", "place": "attic"}),
        ):
            with self.subTest(arguments):
                actual_status, error = self.refuse(**arguments)
                self.assertEqual(status, actual_status, error)
                self.assertIn(message, error)
        self.assertEqual(before, (self.folder / "location_memory.json").read_bytes())

    def test_browser_demo_restores_or_replaces_saved_memory(self) -> None:
        self.ask("teach", value=0.2, name="kitchen")
        saved = (self.folder / "location_memory.json").read_text(encoding="utf-8")

        agent, restored = open_browser_agent(str(self.folder / "second"), saved)
        self.assertTrue(restored)
        self.assertEqual("kitchen", agent.recognize_scalar(0.2).label)

        for name, text, usable in (("new", None, True), ("bad", "{oops", False)):
            agent, restored = open_browser_agent(str(self.folder / name), text)
            self.assertEqual(usable, restored)
            self.assertEqual([], agent.inspect()["locations"])

    def test_browser_import_prepares_a_separate_agent_and_checks_the_export(self) -> None:
        self.ask("teach", value=0.2, name="kitchen")
        self.ask("rename", place="kitchen", name="galley")
        original = self.folder / "location_memory.json"
        contents = original.read_text(encoding="utf-8")
        staging = str(self.folder / "import")
        candidate, response = prepare_browser_import(staging, contents)
        assert candidate is not None
        self.assertEqual("galley", candidate.recognize_scalar(0.2).label)
        self.assertEqual(["kitchen"], json.loads(response)["places"][0]["aliases"])

        payload = json.loads(contents)
        for damaged, explanation in (
            ("", "readable JSON"),
            ("{}", "not a Train of Thought"),
            ('{"schema_version": 99}', "newer version"),
            (json.dumps(dict(payload, confidence_policy=[])), "missing data"),
            (json.dumps(dict(payload, confidence_policy={"tolerance": "broken"})), "damaged"),
            (json.dumps(dict(payload, evidence_records={"bad": {}})), "damaged"),
        ):
            with self.subTest(explanation=explanation):
                candidate, response = prepare_browser_import(staging, damaged)
                self.assertIsNone(candidate)
                self.assertIn(explanation, response)
                self.assertEqual(contents, original.read_text(encoding="utf-8"))


class ServerTests(FolderCase):
    def setUp(self) -> None:
        super().setUp()
        self.server = ui_server.start(self.folder, 0)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()

    def test_serves_every_file_the_page_needs(self) -> None:
        for path, content_type in (
            ("/", "text/html"),
            ("/app.css", "text/css"),
            ("/app.js", "text/javascript"),
            ("/engine.js", "text/javascript"),
            ("/icon.svg", "image/svg+xml"),
            ("/config.json", "application/json"),
        ):
            with self.subTest(path):
                status, headers, content = self.request("GET", path)
                self.assertEqual(200, status)
                self.assertTrue(headers["Content-Type"].startswith(content_type))
                self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
                self.assertTrue(content)
        self.assertEqual(b"", self.request("HEAD", "/")[2])

    def test_unknown_paths_are_not_found(self) -> None:
        for path in ("/missing", "/../server.py", "/%2e%2e/server.py", "/location_memory.json"):
            with self.subTest(path):
                self.assertEqual(404, self.request("GET", path)[0])
        self.assertEqual(404, self.request("POST", "/", b"{}", JSON_REQUEST)[0])

    def test_actions_are_saved_and_exported(self) -> None:
        body = json.dumps({"value": 0.2, "name": "café"}).encode()
        status, _, answer = self.request("POST", "/api/teach", body, JSON_REQUEST)
        self.assertEqual(200, status, answer)
        self.assertEqual(__version__, json.loads(answer)["memory"]["version"])
        self.assertEqual("café", Agent(runtime_dir=self.folder).recognize_scalar(0.2).label)
        exported = self.request("POST", "/api/export", b"{}", JSON_REQUEST)[2]
        self.assertEqual((self.folder / "location_memory.json").read_bytes(), exported)

    def test_other_websites_are_refused(self) -> None:
        body = json.dumps({"value": 0.2, "name": "planted"}).encode()
        port = self.server.server_address[1]
        for headers in (
            {"Content-Type": "text/plain"},
            {"Content-Type": "application/json"},
            {**JSON_REQUEST, "Host": f"evil.example:{port}"},
            {**JSON_REQUEST, "Host": "127.0.0.1.evil.example"},
        ):
            with self.subTest(headers):
                self.assertEqual(403, self.request("POST", "/api/teach", body, headers)[0])
        self.assertEqual(403, self.request("GET", "/", headers={"Host": "evil.example"})[0])
        self.assertEqual([], Agent(runtime_dir=self.folder).inspect()["locations"])

    def test_oversized_and_malformed_requests_are_refused(self) -> None:
        for length in (str(ui_server.MAX_BODY + 1), "-1", "many"):
            with self.subTest(length):
                headers = {**JSON_REQUEST, "Content-Length": length}
                self.assertEqual(413, self.request("POST", "/api/look", None, headers)[0])

    def test_unexpected_failure_is_reported_and_the_server_keeps_running(self) -> None:
        from unittest import mock

        with (
            mock.patch.object(ui_server, "respond", side_effect=RuntimeError("boom")),
            mock.patch.object(ui_server.traceback, "print_exc"),
        ):
            status, _, answer = self.request("POST", "/api/look", b"{}", JSON_REQUEST)
        self.assertEqual(500, status)
        self.assertNotIn(b"boom", answer)
        self.assertEqual(200, self.request("GET", "/")[0])

    def test_a_busy_port_falls_back_to_a_free_one(self) -> None:
        busy = self.server.server_address[1]
        with ui_server.start(self.folder, busy) as second:
            self.assertNotEqual(busy, second.server_address[1])
        with ui_server.start(self.folder, 99999) as third:
            self.assertGreater(third.server_address[1], 0)
