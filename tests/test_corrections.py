"""Corrections, explanations, and repairs: the loop the project is about."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from location_agent import Agent, LabelLookupError
from location_agent.logging import EventLogger
from location_agent.memory import MemoryStore
from location_agent.session import SessionController


class AgentCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = Path(directory.name)
        self.agent = Agent(runtime_dir=self.runtime)

    def _guess(self, value: float) -> str | None:
        return self.agent.recognize_scalar(value).label

    def _places(self) -> dict[str, dict]:
        return {place["canonical_name"]: place for place in self.agent.inspect()["locations"]}

    def _events(self) -> list[dict]:
        lines = (self.runtime / "agent_events.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]


class CorrectionTests(AgentCase):
    def test_wrong_guess_can_be_corrected_to_a_place_already_known(self) -> None:
        kitchen = self.agent.learn_scalar(0.25, "kitchen")
        self.agent.learn_scalar(0.32, "hallway")
        self.assertEqual("kitchen", self._guess(0.28))

        corrected = self.agent.correct_scalar(0.28, kitchen.location_id, "hallway")

        self.assertEqual("hallway", corrected["canonical_name"])
        self.assertEqual("hallway", self._guess(0.28))
        self.assertEqual("kitchen", self._guess(0.25))

    def test_wrong_guess_corrected_to_a_new_place_keeps_the_guessed_place(self) -> None:
        kitchen = self.agent.learn_scalar(0.25, "kitchen")
        self.agent.correct_scalar(0.28, kitchen.location_id, "pantry")

        places = self._places()
        self.assertEqual({"kitchen", "pantry"}, set(places))
        self.assertEqual([], places["pantry"]["aliases"])
        self.assertEqual(1, places["kitchen"]["observation_count"])
        self.assertEqual(1, places["kitchen"]["incorrect_count"])

    def test_correcting_an_exact_example_withdraws_it_from_the_wrong_place(self) -> None:
        kitchen = self.agent.learn_scalar(0.25, "kitchen")
        self.agent.learn_scalar(0.35, "kitchen")

        self.agent.correct_scalar(0.25, kitchen.location_id, "hallway")

        self.assertEqual("hallway", self._guess(0.25))
        self.assertEqual("kitchen", self._guess(0.35))
        self.assertEqual(0.35, self._places()["kitchen"]["span_min"])

    def test_a_place_can_lose_its_only_example_and_be_taught_again(self) -> None:
        kitchen = self.agent.learn_scalar(0.25, "kitchen")
        self.agent.correct_scalar(0.25, kitchen.location_id, "hallway")

        self.assertEqual("hallway", self._guess(0.25))
        self.assertIsNone(self._places()["kitchen"]["span_min"])

        reopened = Agent(runtime_dir=self.runtime)
        relearned = reopened.learn_scalar(0.6, "kitchen")
        self.assertEqual(kitchen.location_id, relearned.location_id)
        self.assertEqual("kitchen", reopened.recognize_scalar(0.61).label)

    def test_recognition_names_the_places_around_it(self) -> None:
        self.agent.learn_scalar(0.25, "kitchen")
        self.agent.learn_scalar(0.9, "house")
        self.assertEqual((), self.agent.recognize_scalar(0.25).context)
        self.agent.relate("house", "kitchen", "contains")
        self.assertEqual(("house",), self.agent.recognize_scalar(0.25).context)

    def test_same_place_correction_renames_and_keeps_the_old_name(self) -> None:
        learned = self.agent.learn_scalar(0.25, "kitchen")
        self.agent.correct_scalar(0.25, learned.location_id, "galley", same_place=True)

        places = self._places()
        self.assertEqual(["galley"], list(places))
        self.assertEqual(["kitchen"], places["galley"]["aliases"])

    def test_correcting_to_the_guessed_name_counts_as_a_confirmation(self) -> None:
        learned = self.agent.learn_scalar(0.25, "kitchen")
        self.agent.correct_scalar(0.26, learned.location_id, "Kitchen")
        self.assertEqual(1, self._places()["kitchen"]["correct_count"])

    def test_a_correction_beats_a_heavily_confirmed_neighbour(self) -> None:
        kitchen = self.agent.learn_scalar(0.25, "kitchen")
        for _ in range(10):
            self.agent.confirm_scalar(0.25, kitchen.location_id)
        self.assertEqual("kitchen", self._guess(0.28))

        self.agent.correct_scalar(0.28, kitchen.location_id, "pantry")
        self.assertEqual("pantry", self._guess(0.28))

    def test_a_correction_inside_a_learned_range_takes_effect(self) -> None:
        hall = self.agent.learn_scalar(0.1, "hall")
        self.agent.learn_scalar(0.3, "hall")
        self.assertEqual("hall", self._guess(0.2))

        self.agent.correct_scalar(0.2, hall.location_id, "bathroom")
        self.assertEqual("bathroom", self._guess(0.2))
        self.assertEqual("hall", self._guess(0.11))

    def test_teaching_a_known_place_again_adds_an_example(self) -> None:
        self.assertTrue(self.agent.learn_scalar(0.25, "kitchen").created)
        again = self.agent.learn_scalar(0.27, "KITCHEN")
        self.assertFalse(again.created)
        self.assertEqual("kitchen", again.label)
        self.assertEqual(2, again.snapshot["observation_count"])

    def test_every_change_is_written_to_the_event_log(self) -> None:
        learned = self.agent.learn_scalar(0.25, "kitchen")
        self.agent.confirm_scalar(0.25, learned.location_id)
        self.agent.correct_scalar(0.28, learned.location_id, "pantry")
        self.agent.rename("pantry", "larder")
        self.agent.add_alias("larder", "store")
        self.agent.relate("kitchen", "larder")
        self.agent.unrelate("kitchen", "larder")
        self.agent.forget("larder")
        self.agent.reset()

        self.assertEqual(
            [
                "model_created",
                "merge_observation",
                "observation_reassigned",
                "label_renamed",
                "label_alias_added",
                "location_containment_added",
                "location_relation_removed",
                "location_forgotten",
                "memory_reset",
            ],
            [event["mutation_kind"] for event in self._events()],
        )


class ExplainTests(AgentCase):
    def test_explains_each_verdict_without_changing_memory(self) -> None:
        self.assertIn("Nothing has been taught", self.agent.explain_scalar(0.5)["reason"])
        learned = self.agent.learn_scalar(0.25, "kitchen")
        before = (self.runtime / "location_memory.json").read_text(encoding="utf-8")

        exact = self.agent.explain_scalar(0.25)
        self.assertEqual("known", exact["verdict"])
        self.assertEqual("You taught me exactly 0.25 for kitchen.", exact["reason"])

        near = self.agent.explain_scalar(0.27)
        self.assertEqual("known", near["verdict"])
        self.assertIn("0.02 away from kitchen", near["reason"])

        self.assertEqual("unsure", self.agent.explain_scalar(0.297)["verdict"])

        far = self.agent.explain_scalar(0.9)
        self.assertEqual("unknown", far["verdict"])
        self.assertIn("only accept matches within 0.05", far["reason"])
        self.assertEqual("kitchen", far["candidates"][0]["label"])

        self.assertEqual(
            before, (self.runtime / "location_memory.json").read_text(encoding="utf-8")
        )
        self.agent.confirm_scalar(0.27, learned.location_id)
        self.assertIn("confirmed kitchen 1 time,", self.agent.explain_scalar(0.26)["reason"])

    def test_explanation_agrees_with_recognition(self) -> None:
        for value, name in ((0.1, "cellar"), (0.13, "garage"), (0.5, "office"), (0.52, "study")):
            self.agent.learn_scalar(value, name)
        for step in range(101):
            value = step / 100
            result = self.agent.recognize_scalar(value)
            explained = self.agent.explain_scalar(value)
            self.assertEqual(result.is_known, explained["verdict"] == "known", value)
            if result.is_known:
                self.assertEqual(result.label, explained["candidates"][0]["label"], value)


class RepairTests(AgentCase):
    def test_forget_removes_the_place_and_everything_attached(self) -> None:
        self.agent.learn_scalar(0.2, "house")
        self.agent.learn_scalar(0.25, "kitchen")
        self.agent.relate("house", "kitchen")
        photo = self.runtime / "kitchen.png"
        photo.write_bytes(b"pixels")
        self.agent.learn_sensor(self.agent.sense(photo).bundle, "kitchen")

        self.agent.forget("kitchen")

        self.assertFalse(self.agent.sense(photo).is_known)
        self.assertEqual({"house"}, set(self._places()))
        self.assertEqual([], self._places()["house"]["contains"])
        saved = (self.runtime / "location_memory.json").read_text(encoding="utf-8")
        self.assertNotIn("kitchen", saved)
        self.assertEqual({"house"}, set(self._reopened_places()))
        with self.assertRaises(LabelLookupError):
            self.agent.forget("kitchen")

    def _reopened_places(self) -> dict[str, dict]:
        reopened = Agent(runtime_dir=self.runtime)
        return {place["canonical_name"]: place for place in reopened.inspect()["locations"]}

    def test_a_backwards_relation_can_be_undone(self) -> None:
        self.agent.learn_scalar(0.2, "house")
        self.agent.learn_scalar(0.4, "kitchen")
        self.assertTrue(self.agent.relate("kitchen", "house"))
        with self.assertRaises(ValueError):
            self.agent.relate("house", "kitchen")

        self.assertEqual(1, self.agent.unrelate("house", "kitchen"))
        self.assertTrue(self.agent.relate("house", "kitchen"))
        self.assertEqual(["kitchen"], self._places()["house"]["contains"])
        self.assertEqual(0, self.agent.unrelate("house", "house"))

    def test_relate_rejects_nonsense(self) -> None:
        self.agent.learn_scalar(0.2, "house")
        with self.assertRaises(ValueError):
            self.agent.relate("house", "house")
        with self.assertRaises(ValueError):
            self.agent.relate("house", "house", kind="near")


class SharedAccessTests(AgentCase):
    def test_many_threads_can_teach_at_once(self) -> None:
        errors: list[BaseException] = []

        def teach(index: int) -> None:
            try:
                self.agent.learn_scalar(index / 100, f"place {index}")
                self.agent.recognize_scalar(index / 100)
                self.agent.inspect()
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=teach, args=(index,)) for index in range(40)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual([], errors)
        self.assertEqual(
            40, len(MemoryStore(self.runtime / "location_memory.json").inspect_models())
        )
        self.assertEqual([], list(self.runtime.glob("*.tmp")) + list(self.runtime.glob(".*.tmp")))

    def test_two_agents_on_one_file_see_each_others_changes(self) -> None:
        other = Agent(runtime_dir=self.runtime)
        self.agent.learn_scalar(0.2, "house")
        other.learn_scalar(0.6, "garden")
        self.agent.learn_scalar(0.9, "beach")

        self.assertEqual({"house", "garden", "beach"}, set(self._places()))
        self.assertEqual("beach", other.recognize_scalar(0.9).label)

    def test_batch_saves_once(self) -> None:
        saves = []
        original = self.agent.store._write_payload
        self.agent.store._write_payload = lambda payload: (saves.append(1), original(payload))
        with self.agent.batch():
            for index in range(20):
                self.agent.learn_scalar(index / 20, f"place {index}")
        self.assertEqual(1, len(saves))
        self.assertEqual(20, len(Agent(runtime_dir=self.runtime).inspect()["locations"]))


class TerminalCorrectionTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = Path(directory.name)
        self.memory_path = self.runtime / "location_memory.json"

    def _run(self, *answers: str, quiet: bool = False) -> str:
        pending = list(answers)
        lines: list[str] = []

        def answer(prompt: str) -> str:
            lines.append(prompt)
            if not pending:
                raise EOFError
            value = pending.pop(0)
            if value == "^C":
                raise KeyboardInterrupt
            return value

        SessionController(
            store=MemoryStore(self.memory_path),
            event_logger=EventLogger(self.runtime / "agent_events.jsonl"),
            input_func=answer,
            output_func=lines.append,
            quiet=quiet,
        ).run()
        return "\n".join(lines)

    def _names(self) -> set[str]:
        return {place["canonical_name"] for place in MemoryStore(self.memory_path).inspect_models()}

    def test_correcting_to_a_known_place_works(self) -> None:
        text = self._run("0.25", "kitchen", "0.32", "hallway", "0.28", "no", "hallway", "quit")
        self.assertIn("Got it: 0.28 is hallway, not kitchen. I still know kitchen.", text)
        self.assertEqual({"kitchen", "hallway"}, self._names())

    def test_correcting_to_a_new_name_asks_whether_it_is_a_new_place(self) -> None:
        text = self._run("0.25", "kitchen", "0.28", "no", "pantry", "what", "new", "quit")
        self.assertIn("Is pantry a new place, or a better name for kitchen?", text)
        self.assertIn("Please type new or rename", text)
        self.assertEqual({"kitchen", "pantry"}, self._names())

    def test_every_question_can_be_cancelled_or_quit(self) -> None:
        self._run("0.25", "kitchen", "0.6", "office", "quit")
        questions = {
            "a new place": ["0.9"],
            "a guess": ["0.25"],
            "a correction": ["0.25", "no"],
            "new or rename": ["0.25", "no", "pantry"],
            "rename": ["rename"],
            "rename target": ["rename", "kitchen"],
            "alias": ["alias"],
            "contain": ["contain"],
            "contain child": ["contain", "office"],
            "overlap": ["overlap"],
            "unlink": ["unlink"],
            "context": ["context"],
            "forget": ["forget"],
            "forget confirmation": ["forget kitchen"],
            "reset": ["reset"],
            "sense": ["sense"],
            "concept": ["concept"],
            "relate": ["relate"],
        }
        before = MemoryStore(self.memory_path).inspect_models()
        for name, steps in questions.items():
            with self.subTest(question=name):
                self.assertIn("Nothing was changed.", self._run(*steps, "cancel", "quit"))
                self.assertIn("goodbye", self._run(*steps, "quit"))
                self.assertIn("goodbye", self._run(*steps, "^C"))
                self.assertEqual(before, MemoryStore(self.memory_path).inspect_models())

    def test_editing_an_empty_memory_explains_instead_of_looping(self) -> None:
        for command in ("rename", "alias", "contain", "forget", "context"):
            with self.subTest(command=command):
                text = self._run(command, "kitchen", "quit")
                self.assertIn("I haven't learned any places yet", text)
                self.assertIn("goodbye", text)

    def test_unknown_place_lists_the_known_ones(self) -> None:
        text = self._run("0.25", "kitchen", "forget kichen", "kitchen", "yes", "quit")
        self.assertIn('I don\'t know a place called "kichen". I know: kitchen.', text)
        self.assertEqual(set(), self._names())

    def test_mistyped_numbers_get_specific_help(self) -> None:
        text = self._run("hello", "25", "-3", "", "quit")
        self.assertIn("Type 'help' to see the commands.", text)
        self.assertIn("For 25%, type 0.25.", text)
        self.assertIn("-3 is out of range.", text)

    def test_why_explains_the_last_guess_or_any_value(self) -> None:
        text = self._run("why", "0.25", "kitchen", "0.27", "yes", "why", "why 0.9", "why x", "quit")
        self.assertIn("Give me a brightness first", text)
        self.assertIn("kitchen: 0 away", text)
        self.assertIn("too far away", text)

    def test_dragged_file_paths_are_understood(self) -> None:
        photo = self.runtime / "my room.png"
        photo.write_bytes(b"pixels")
        # macOS and Linux terminals escape spaces; Windows terminals add quotes.
        escaped = f'"{photo}"' if os.name == "nt" else str(photo).replace(" ", "\\ ")
        text = self._run(f"sense {escaped}", "den", f"sense '{photo}'", "yes", "quit")
        self.assertIn("I'll recognize this exact file, not other pictures.", text)
        self.assertIn("I think this is den (100% sure).", text)

    def test_distant_example_needs_confirmation_when_correcting(self) -> None:
        text = self._run(
            "0.25", "kitchen", "0.9", "beach", "0.27", "no", "beach", "no", "kitchen", "quit"
        )
        self.assertIn("That is unusually far from beach", text)
        self.assertEqual({"kitchen", "beach"}, self._names())


if __name__ == "__main__":
    unittest.main()
