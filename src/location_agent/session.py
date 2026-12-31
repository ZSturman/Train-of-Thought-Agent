from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from location_agent.logging import EventLogger
from location_agent.memory import LabelConflictError, LabelLookupError, MemoryStore
from location_agent.models import (
    VALID_CONCEPT_KINDS,
    VALID_RELATION_RULES,
    ImageAdapter,
    LocationModel,
    NormalizedObservation,
    ObservationError,
    SensorObservationError,
    normalize_label_name,
)

InputFunc = Callable[[str], str]
OutputFunc = Callable[[str], None]

_QUIT_WORDS = frozenset({"quit", "exit"})

_WELCOME_BANNER = """\
Train of Thought Agent

I learn to recognize places from one simple sense: how bright they are.
You give me a brightness from 0 (pitch dark) to 1 (blinding), I guess where
we are, and you tell me if I'm right. I remember everything you teach me.

Try it now: type 0.25 and press Return.
Type 'help' for everything else, or 'quit' to leave."""

_HELP_TEXT = """\
Teach and test me
  0.25              any number from 0 (dark) to 1 (bright): I guess, or ask
  sense photo.jpg   show me a file; I recognize that exact file next time

See what I remember
  inspect           every place I know
  why               explain my last guess ('why 0.3' explains any value)
  context           which places are around a place

Fix what I remember
  rename            give a place a better name (the old one still works)
  alias             give a place a second name
  forget kitchen    forget one place
  reset             forget everything (a dated backup is kept)

Describe how places fit together
  contain           a house contains a kitchen
  overlap           two places that share space
  unlink            undo a contain or overlap

Experimental: named ideas that are not places
  concept, relate, concepts

At any question, type 'cancel' to go back. 'quit' always leaves."""

_WELCOME_QUIET = "agent online"


class _Cancelled(Exception):
    """The user backed out of a question; nothing was changed."""


class _QuitRequested(Exception):
    """The user asked to leave from inside a question."""


class SessionController:
    """Interactive terminal loop with injectable I/O for testing."""

    def __init__(
        self,
        *,
        store: MemoryStore,
        event_logger: EventLogger,
        input_func: InputFunc = input,
        output_func: OutputFunc = print,
        session_id: str | None = None,
        quiet: bool = False,
    ):
        self.store = store
        self.event_logger = event_logger
        self.input_func = input_func
        self.output_func = output_func
        self.session_id = session_id or uuid.uuid4().hex
        self.quiet = quiet
        self._image_adapter = ImageAdapter()
        self._observations_this_session = 0
        self._locations_learned = 0
        self._correct_guesses = 0
        self._wrong_guesses = 0
        self._observations_merged = 0
        self._last_observation: NormalizedObservation | None = None

    # -- prompt / message strings (quiet vs verbose) -----------------

    @property
    def _observation_prompt(self) -> str:
        if self.quiet:
            return "observation[0.0-1.0|quit]: "
        return "\nBrightness (0 to 1), or a command: "

    @property
    def _feedback_prompt(self) -> str:
        if self.quiet:
            return "correct?[1/0]: "
        return "Is that right? (yes/no): "

    @property
    def _label_prompt(self) -> str:
        if self.quiet:
            return "label: "
        return "What is this place called? "

    @property
    def _rename_source_prompt(self) -> str:
        if self.quiet:
            return "rename from: "
        return "Which place should I rename? "

    @property
    def _rename_target_prompt(self) -> str:
        if self.quiet:
            return "rename to: "
        return "What should it be called instead? "

    @property
    def _alias_source_prompt(self) -> str:
        if self.quiet:
            return "alias for: "
        return "Which place needs a second name? "

    @property
    def _alias_target_prompt(self) -> str:
        if self.quiet:
            return "alias name: "
        return "What else is it called? "

    @property
    def _contain_parent_prompt(self) -> str:
        if self.quiet:
            return "contain parent: "
        return "Which is the bigger place (for example, house)? "

    @property
    def _contain_child_prompt(self) -> str:
        if self.quiet:
            return "contain child: "
        return "Which place is inside it (for example, kitchen)? "

    @property
    def _overlap_first_prompt(self) -> str:
        if self.quiet:
            return "overlap first: "
        return "Which place overlaps another? "

    @property
    def _overlap_second_prompt(self) -> str:
        if self.quiet:
            return "overlap second: "
        return "Which place does it overlap? "

    @property
    def _context_location_prompt(self) -> str:
        if self.quiet:
            return "context for: "
        return "Which place? "

    @property
    def _concept_name_prompt(self) -> str:
        if self.quiet:
            return "concept name: "
        return "What is the concept name? "

    @property
    def _concept_kind_prompt(self) -> str:
        kinds = ", ".join(sorted(VALID_CONCEPT_KINDS))
        if self.quiet:
            return f"concept kind [{kinds}]: "
        return f"What kind of concept? ({kinds}): "

    @property
    def _relate_source_prompt(self) -> str:
        if self.quiet:
            return "relate source: "
        return "Which source concept? "

    @property
    def _relate_target_prompt(self) -> str:
        if self.quiet:
            return "relate target: "
        return "Which target concept? "

    @property
    def _relate_kind_prompt(self) -> str:
        concept_kinds = [k for k, v in VALID_RELATION_RULES.items() if ("concept", "concept") in v]
        kinds_str = ", ".join(sorted(concept_kinds))
        if self.quiet:
            return f"relation kind [{kinds_str}]: "
        return f"What relation kind? ({kinds_str}): "

    @property
    def _sensor_path_prompt(self) -> str:
        if self.quiet:
            return "sensor path: "
        return "Path to the file: "

    def _msg_guess(self, label: str, confidence: float) -> str:
        if self.quiet:
            return f"guess: {label} (confidence={confidence:.2f})"
        pct = confidence * 100
        return f"I think this is {label} ({pct:.0f}% sure)."

    def _msg_ask_unknown(self) -> str:
        if self.quiet:
            return "where am i"
        return "I don't know this place yet."

    def _msg_uncertain_guess(self, label: str, confidence: float) -> str:
        if self.quiet:
            return f"uncertain: {label} (confidence={confidence:.2f})"
        pct = confidence * 100
        return f"I'm not sure, but it could be {label} ({pct:.0f}% sure)."

    def _msg_outlier_warning(self, label: str, prototype: float) -> str:
        if self.quiet:
            return f"outlier: far from {label} @ {prototype:.6f}. merge?[yes/no]"
        return (
            f"That is unusually far from {label} (about {prototype:.3g}). "
            f"Remember it as {label} anyway?"
        )

    def _msg_ask_wrong(self) -> str:
        if self.quiet:
            return "where am i"
        return "Thanks for telling me. Where are we, then?"

    def _msg_learned(self, obs_val: float, label: str) -> str:
        if self.quiet:
            return ""
        return f"Learned: {obs_val:g} is {label}. Try a nearby number to see me guess."

    def _msg_reused(self, obs_val: float, label: str) -> str:
        if self.quiet:
            return ""
        return f"Got it: {obs_val:g} is {label} too."

    def _msg_correct_confirmed(self) -> str:
        if self.quiet:
            return ""
        return "Great, I'll remember that."

    def _msg_corrected(self, old_label: str, new_label: str) -> str:
        if self.quiet:
            return ""
        return f"Renamed {old_label} to {new_label}. The old name still works."

    def _msg_reassigned(
        self, obs_val: float, wrong_label: str, right_label: str, *, still_known: bool
    ) -> str:
        if self.quiet:
            return ""
        rest = (
            f"I still know {wrong_label}."
            if still_known
            else f"That was my only example of {wrong_label}; show it to me again some time."
        )
        return f"Got it: {obs_val:g} is {right_label}, not {wrong_label}. {rest}"

    def _new_or_rename_prompt(self, new_label: str, guessed_label: str) -> str:
        if self.quiet:
            return "new place or rename?[new/rename]: "
        return f"Is {new_label} a new place, or a better name for {guessed_label}? (new/rename): "

    def _msg_forget_confirm(self, label: str) -> str:
        if self.quiet:
            return f"forget {label}?[yes/no]: "
        return f"Forget {label} and everything about it? (yes/no): "

    def _msg_forgotten(self, label: str) -> str:
        return f"forgot: {label}" if self.quiet else f"Done. I no longer know {label}."

    def _msg_unlinked(self, first: str, second: str, removed: int) -> str:
        if self.quiet:
            return f"unlinked: {first} | {second} ({removed})"
        if not removed:
            return f"{first} and {second} were not connected."
        return f"Done. {first} and {second} are no longer connected."

    def _msg_cancelled(self) -> str:
        return "cancelled" if self.quiet else "Cancelled. Nothing was changed."

    def _msg_invalid_observation(self, raw: str, error: str) -> str:
        if self.quiet:
            return error
        try:
            number = float(raw)
        except ValueError:
            return (
                "I need a number from 0 (dark) to 1 (bright), such as 0.25, or a command. "
                "Type 'help' to see the commands."
            )
        hint = f" For {number:g}%, type {number / 100:g}." if 1 < number <= 100 else ""
        return f"Brightness goes from 0 (dark) to 1 (bright), so {raw} is out of range.{hint}"

    def _known_places_hint(self) -> str:
        names = [str(model["canonical_name"]) for model in self.store.inspect_models()]
        if not names:
            return " I haven't learned any places yet; type a brightness such as 0.25 to start."
        shown = ", ".join(names[:8]) + (", ..." if len(names) > 8 else "")
        return f" I know: {shown}."

    def _msg_invalid_feedback(self) -> str:
        if self.quiet:
            return "invalid feedback: enter 1 or 0"
        return "Please answer yes or no, or type 'cancel'."

    def _msg_reset_confirm(self) -> str:
        if self.quiet:
            return "reset all memory?[yes/no]: "
        return "Forget every place? A backup is kept. (yes/no): "

    def _msg_reset_done(self, count: int) -> str:
        if self.quiet:
            return f"reset: {count} models cleared"
        return f"Done. I forgot {_count(count, 'place')}."

    def _msg_reset_cancelled(self) -> str:
        if self.quiet:
            return "reset cancelled"
        return "Nothing was changed."

    def _msg_label_not_found(self, name: str) -> str:
        if self.quiet:
            return f"label not found: {name}"
        return f'I don\'t know a place called "{name}".{self._known_places_hint()}'

    def _msg_label_conflict(self, message: str) -> str:
        if self.quiet:
            return f"label conflict: {message}"
        return f"{message[:1].upper()}{message[1:]}. Please choose a different name."

    def _msg_renamed(self, old_name: str, new_name: str) -> str:
        if self.quiet:
            return f"renamed: {old_name} -> {new_name}"
        return f"Renamed {old_name} to {new_name}. The old name still works."

    def _msg_alias_added(self, alias: str, canonical_name: str) -> str:
        if self.quiet:
            return f"alias-added: {alias} -> {canonical_name}"
        return f"{canonical_name} is now also called {alias}."

    def _msg_no_change(self, label: str) -> str:
        if self.quiet:
            return f"unchanged: {label}"
        return f"No change: {label} already means that place."

    def _msg_relation_added(self, relation_kind: str, source: str, target: str) -> str:
        if self.quiet:
            if relation_kind == "contains":
                return f"contains: {source} -> {target}"
            return f"overlaps: {source} <-> {target}"
        if relation_kind == "contains":
            return f"Got it: {target} is inside {source}."
        return f"Got it: {source} and {target} overlap."

    def _msg_relation_no_change(self, relation_kind: str, source: str, target: str) -> str:
        if self.quiet:
            if relation_kind == "contains":
                return f"unchanged contains: {source} -> {target}"
            return f"unchanged overlaps: {source} <-> {target}"
        if relation_kind == "contains":
            return f"No change: {target} was already inside {source}."
        return f"No change: {source} and {target} already overlap."

    def _msg_relation_self(self, relation_kind: str, label: str) -> str:
        if self.quiet:
            if relation_kind == "contains":
                return f"unchanged contains: {label} -> {label}"
            return f"unchanged overlaps: {label} <-> {label}"
        if relation_kind == "contains":
            return f"No change: {label} cannot be inside itself."
        return f"No change: {label} cannot overlap itself."

    def _msg_active_context(self, names: list[str]) -> str:
        joined = ", ".join(names)
        if self.quiet:
            return f"active-context: {joined}"
        return f"So we are in: {joined}."

    def _msg_cycle_rejected(self, detail: str) -> str:
        if self.quiet:
            return f"cycle rejected: {detail}"
        return f"That can't be right: {detail}."

    def _msg_context_no_relations(self, name: str) -> str:
        if self.quiet:
            return f"active-context: {name}"
        return f"{name} is not inside or overlapping any place I know. Use 'contain' to add one."

    def _msg_concept_created(self, name: str, kind: str) -> str:
        if self.quiet:
            return f"concept: {name} ({kind})"
        return f'Created concept "{name}" (kind: {kind}).'

    def _msg_concept_exists(self, name: str) -> str:
        if self.quiet:
            return f"concept exists: {name}"
        return f'Concept "{name}" already exists.'

    def _msg_concept_not_found(self, name: str) -> str:
        if self.quiet:
            return f"concept not found: {name}"
        return f'I could not find a concept named "{name}".'

    def _msg_concept_linked(self, source: str, kind: str, target: str) -> str:
        if self.quiet:
            return f"linked: {source} -{kind}-> {target}"
        return f'Linked: "{source}" -{kind}-> "{target}".'

    def _msg_concept_link_exists(self, source: str, kind: str, target: str) -> str:
        if self.quiet:
            return f"unchanged: {source} -{kind}-> {target}"
        return f'No change — "{source}" -{kind}-> "{target}" already exists.'

    def _msg_invalid_concept_kind(self, kind: str) -> str:
        valid = ", ".join(sorted(VALID_CONCEPT_KINDS))
        if self.quiet:
            return f"invalid kind: {kind}. valid: {valid}"
        return f'Invalid concept kind "{kind}". Valid kinds: {valid}.'

    def _msg_invalid_relation_kind(self, kind: str) -> str:
        concept_kinds = sorted(
            k for k, v in VALID_RELATION_RULES.items() if ("concept", "concept") in v
        )
        valid = ", ".join(concept_kinds)
        if self.quiet:
            return f"invalid relation: {kind}. valid: {valid}"
        return f'Invalid relation kind "{kind}". Valid concept-to-concept kinds: {valid}.'

    def _msg_sensor_known(self, media_kind: str) -> str:
        if self.quiet:
            return f"sensor: recognized {media_kind}"
        return f"I've seen this exact {media_kind} file before."

    def _msg_sensor_unknown(self, media_kind: str) -> str:
        if self.quiet:
            return f"sensor: new {media_kind}"
        return f"This {media_kind} file is new to me."

    def _msg_sensor_learned(self, label: str, media_kind: str, created: bool) -> str:
        if self.quiet:
            return ""
        if created:
            return f"Learned: this {media_kind} is {label}. I'll recognize this exact file, not other pictures."
        return f"Got it: this {media_kind} is {label} too."

    def _format_inspect(self) -> str:
        models = self.store.inspect_models()
        if not models:
            if self.quiet:
                return "empty"
            return (
                "I don't remember any places yet. Type a brightness such as 0.25 to teach me one."
            )

        lines = []
        if not self.quiet:
            lines.append(f"I remember {_count(len(models), 'place')}:")
            for model in models:
                lines.append("")
                lines.append(f"  {model['canonical_name']}")
                lines.extend(f"    {fact}" for fact in _place_facts(model))
        else:
            for model in models:
                aliases = ",".join(model["aliases"])
                prototype = "na" if model["prototype"] is None else f"{model['prototype']:.6f}"
                active_context = ",".join(model["active_context"])
                contains = ",".join(model["contains"])
                contained_by = ",".join(model["contained_by"])
                overlaps = ",".join(model["overlaps"])
                lines.append(
                    f"{model['canonical_name']}|{aliases}|{model['label_id']}|"
                    f"{prototype}|{model['spread']:.6f}|"
                    f"{model['observation_count']}|{len(model['rename_history'])}|"
                    f"{active_context}|{contains}|{contained_by}|{overlaps}"
                )
        return "\n".join(lines)

    def _handle_reset(self) -> None:
        if self._prompt_yes_no(self._msg_reset_confirm()):
            count = self.store.reset_memory()
            self.output_func(self._msg_reset_done(count))
            self.event_logger.log(
                "memory_mutation",
                session_id=self.session_id,
                mutation_kind="memory_reset",
                notes=f"user_reset_{count}_models",
            )
        else:
            self.output_func(self._msg_reset_cancelled())

    def _handle_forget(self, name: str = "") -> None:
        label = self._resolve_place(name, "forget: " if self.quiet else "Which place? ")
        if not self._prompt_yes_no(self._msg_forget_confirm(label)):
            self.output_func(self._msg_cancelled())
            return
        snapshot = self.store.forget_location(label)
        self.output_func(self._msg_forgotten(label))
        self.event_logger.log(
            "memory_mutation",
            session_id=self.session_id,
            mutation_kind="location_forgotten",
            old_record=snapshot,
            notes="forget_command",
        )

    def _handle_unlink(self) -> None:
        first = self._resolve_place("", "unlink first: " if self.quiet else "Which place? ")
        second = self._resolve_place(
            "", "unlink second: " if self.quiet else f"Disconnect {first} from which place? "
        )
        removed = self.store.unlink_locations(first, second)
        self.output_func(self._msg_unlinked(first, second, removed))
        if removed:
            self.event_logger.log(
                "memory_mutation",
                session_id=self.session_id,
                mutation_kind="location_relation_removed",
                notes=f"unlink_command: {first} | {second}",
            )

    def _handle_why(self, raw_value: str = "") -> None:
        observation = self._last_observation
        if raw_value:
            try:
                observation = NormalizedObservation.parse(raw_value)
            except ObservationError as exc:
                self.output_func(self._msg_invalid_observation(raw_value, str(exc)))
                return
        if observation is None:
            self.output_func(
                "no observation yet"
                if self.quiet
                else "Give me a brightness first, or ask about one directly: why 0.25"
            )
            return
        ranked = self.store.rank_candidates(observation)
        if not ranked:
            self.output_func(self._format_inspect())
            return
        tolerance = self.store.tolerance
        if not self.quiet:
            self.output_func(
                f"For {observation.value:g} I compared every place I know. I only accept a "
                f"match within {tolerance:g}; closer means more sure."
            )
        for candidate in ranked[:5]:
            name = self.store.snapshot_location(candidate.model)["canonical_name"]
            if self.quiet:
                self.output_func(
                    f"candidate: {name} distance={candidate.distance:.6f} "
                    f"confidence={candidate.confidence:.2f}"
                )
                continue
            verdict = (
                f"{candidate.confidence * 100:.0f}% sure"
                if candidate.confidence > 0
                else "too far away"
            )
            self.output_func(
                f"  {name}: {candidate.distance:.3g} away "
                f"(closest example {candidate.nearest_example:g}), {verdict}"
            )

    def _resolve_place(self, name: str, prompt: str) -> str:
        """The main name of a known place, asking again until one is given."""
        while True:
            candidate = name or self._prompt_text(prompt)
            resolved = self.store.lookup_by_label_name(candidate)
            if resolved is not None:
                return resolved[1].canonical_name
            self.output_func(self._msg_label_not_found(candidate))
            if not self.store.inspect_models():
                raise _Cancelled
            name = ""

    def _handle_rename(self) -> None:
        source = self._resolve_place("", self._rename_source_prompt)

        while True:
            target = self._prompt_text(self._rename_target_prompt)
            try:
                old_snapshot, new_snapshot = self.store.rename_label(source, target)
            except LabelConflictError as exc:
                self.output_func(self._msg_label_conflict(str(exc)))
                continue
            break

        if old_snapshot == new_snapshot:
            self.output_func(self._msg_no_change(new_snapshot["canonical_name"]))
            return

        self.output_func(
            self._msg_renamed(
                old_snapshot["canonical_name"],
                new_snapshot["canonical_name"],
            )
        )
        self.event_logger.log(
            "memory_mutation",
            session_id=self.session_id,
            mutation_kind="label_renamed",
            old_record=old_snapshot,
            new_record=new_snapshot,
            notes="rename_command",
        )

    def _handle_alias(self) -> None:
        source = self._resolve_place("", self._alias_source_prompt)

        while True:
            alias = self._prompt_text(self._alias_target_prompt)
            try:
                old_snapshot, new_snapshot = self.store.add_alias(source, alias)
            except LabelConflictError as exc:
                self.output_func(self._msg_label_conflict(str(exc)))
                continue
            break

        if old_snapshot == new_snapshot:
            self.output_func(self._msg_no_change(alias))
            return

        self.output_func(self._msg_alias_added(alias.strip(), new_snapshot["canonical_name"]))
        self.event_logger.log(
            "memory_mutation",
            session_id=self.session_id,
            mutation_kind="label_alias_added",
            old_record=old_snapshot,
            new_record=new_snapshot,
            notes="alias_command",
        )

    def _handle_context_query(self, name: str = "") -> None:
        resolved = self.store.lookup_by_label_name(
            self._resolve_place(name, self._context_location_prompt)
        )
        if resolved is None:
            raise LabelLookupError("place disappeared while it was being looked up")
        model, label = resolved
        names = self.store.active_context_names(model)
        if len(names) <= 1:
            self.output_func(self._msg_context_no_relations(label.canonical_name))
        else:
            self.output_func(self._msg_active_context(names))
        self.event_logger.log(
            "query",
            session_id=self.session_id,
            notes=f"context_command: {label.canonical_name} -> {','.join(names)}",
        )

    def _handle_concept_create(self) -> None:
        name = self._prompt_text(self._concept_name_prompt)
        while True:
            kind = self._prompt_text(self._concept_kind_prompt).strip().lower()
            if kind in VALID_CONCEPT_KINDS:
                break
            self.output_func(self._msg_invalid_concept_kind(kind))

        existing = self.store.lookup_concept_by_name(name)
        node = self.store.create_concept(name, concept_kind=kind)
        if existing is not None:
            self.output_func(self._msg_concept_exists(name))
        else:
            self.output_func(self._msg_concept_created(name, kind))
            self.event_logger.log(
                "memory_mutation",
                session_id=self.session_id,
                mutation_kind="concept_created",
                new_record=node.to_dict(),
                notes=f"concept_create: {name} ({kind})",
            )

    def _handle_relate(self) -> None:
        while True:
            source = self._prompt_text(self._relate_source_prompt).strip()
            source_node = self.store.lookup_concept_by_name(source)
            if source_node is not None:
                break
            self.output_func(self._msg_concept_not_found(source))

        while True:
            target = self._prompt_text(self._relate_target_prompt).strip()
            target_node = self.store.lookup_concept_by_name(target)
            if target_node is not None:
                break
            self.output_func(self._msg_concept_not_found(target))

        concept_kinds = sorted(
            k for k, v in VALID_RELATION_RULES.items() if ("concept", "concept") in v
        )
        while True:
            kind = self._prompt_text(self._relate_kind_prompt).strip().lower()
            if kind in concept_kinds:
                break
            self.output_func(self._msg_invalid_relation_kind(kind))

        edge, created = self.store.link_concepts(source, target, relation_kind=kind)
        if created:
            self.output_func(self._msg_concept_linked(source, kind, target))
            self.event_logger.log(
                "memory_mutation",
                session_id=self.session_id,
                mutation_kind="concept_relation_added",
                new_record=edge.to_dict(),
                notes=f"relate_command: {source} -{kind}-> {target}",
            )
        else:
            self.output_func(self._msg_concept_link_exists(source, kind, target))

    def _format_concepts_inspect(self) -> str:
        concepts = self.store.inspect_concepts()
        if not concepts:
            if self.quiet:
                return "concepts: (none)"
            return "No concepts have been created yet."
        lines: list[str] = []
        if not self.quiet:
            lines.append("=== Concepts ===")
        _REL_KEYS = (
            "supports",
            "supported_by",
            "composes",
            "composed_by",
            "supports_hypothesis",
            "hypothesis_supported_by",
        )
        for c in concepts:
            name = c["concept_name"]
            kind_tag = f" ({c['concept_kind']})" if not self.quiet else f"({c['concept_kind']})"
            rel_pairs: list[tuple[str, str]] = []
            for rk in _REL_KEYS:
                for target in c.get(rk, []):
                    rel_pairs.append((rk, target))
            if self.quiet:
                rel_str = ", ".join(f"-{rk}-> {t}" for rk, t in rel_pairs) if rel_pairs else ""
                lines.append(f"  {name}{kind_tag}" + (f" [{rel_str}]" if rel_str else ""))
            else:
                lines.append(f"  {name}{kind_tag}")
                for rk, t in rel_pairs:
                    lines.append(f"    -> {rk} -> {t}")
        return "\n".join(lines)

    def _handle_location_relation(
        self,
        *,
        relation_kind: str,
        source_prompt: str,
        target_prompt: str,
        mutation_kind: str,
        notes: str,
    ) -> None:
        source_name = self._resolve_place("", source_prompt)
        target_name = self._resolve_place("", target_prompt)
        if source_name == target_name:
            self.output_func(self._msg_relation_self(relation_kind, source_name))
            return

        try:
            edge, created = self.store.link_locations(
                source_name,
                target_name,
                relation_kind=relation_kind,
            )
        except ValueError as exc:
            self.output_func(self._msg_cycle_rejected(str(exc)))
            return
        if not created:
            self.output_func(self._msg_relation_no_change(relation_kind, source_name, target_name))
            return

        self.output_func(self._msg_relation_added(relation_kind, source_name, target_name))
        self.event_logger.log(
            "memory_mutation",
            session_id=self.session_id,
            mutation_kind=mutation_kind,
            new_record=None if edge is None else edge.to_dict(),
            notes=notes,
        )

    def _prompt_sensor_path(self) -> str:
        return self._prompt_text(self._sensor_path_prompt, empty="sensor path cannot be empty")

    def _handle_sensor_input(self, inline_path: str | None = None) -> None:
        raw_path = inline_path.strip() if inline_path else ""
        while True:
            candidate = raw_path or self._prompt_sensor_path()
            try:
                bundle = self._image_adapter.observe(candidate)
                sensor_observation = self._image_adapter.sensor_observation_from_bundle(bundle)
            except SensorObservationError as exc:
                self.output_func(str(exc))
                raw_path = ""
                continue
            if sensor_observation is None:
                self.output_func("could not read sensor data from bundle")
                raw_path = ""
                continue
            break

        self._observations_this_session += 1
        self.event_logger.log(
            "observation",
            session_id=self.session_id,
            sensor_observation=sensor_observation,
            bundle_id=bundle.bundle_id,
            adapter_id=bundle.adapter_id,
            notes="sensor_input_via_adapter",
        )
        recognized = self.store.lookup_sensor_binding(sensor_observation.fingerprint)

        if recognized is not None:
            _, model, label_node = recognized
            guessed_label = label_node.canonical_name
            self.output_func(self._msg_sensor_known(sensor_observation.media_kind))
            self.output_func(self._msg_guess(guessed_label, 1.0))
            self.event_logger.log(
                "decision",
                session_id=self.session_id,
                sensor_observation=sensor_observation,
                bundle_id=bundle.bundle_id,
                guessed_label=guessed_label,
                confidence=1.0,
                notes="guess_known_location_from_sensor",
            )
            feedback = self._prompt_feedback()
            self.event_logger.log(
                "feedback",
                session_id=self.session_id,
                sensor_observation=sensor_observation,
                bundle_id=bundle.bundle_id,
                guessed_label=guessed_label,
                confidence=1.0,
                feedback=feedback,
            )
            if feedback == 1:
                old_snapshot, new_snapshot, _ = self.store.bind_sensor_bundle(
                    bundle,
                    sensor_observation,
                    guessed_label,
                )
                self._correct_guesses += 1
                self.output_func(self._msg_correct_confirmed())
                self.event_logger.log(
                    "memory_mutation",
                    session_id=self.session_id,
                    sensor_observation=sensor_observation,
                    bundle_id=bundle.bundle_id,
                    guessed_label=guessed_label,
                    confidence=1.0,
                    feedback=feedback,
                    mutation_kind="sensor_binding_reinforced",
                    old_record=old_snapshot,
                    new_record=new_snapshot,
                    notes="sensor_guess_confirmed",
                )
                self._emit_active_context(new_snapshot)
                return

            self.output_func(self._msg_ask_wrong())
            corrected_label = self._prompt_label()
            old_snapshot, new_snapshot, created = self.store.bind_sensor_bundle(
                bundle,
                sensor_observation,
                corrected_label,
            )
            self._wrong_guesses += 1
            self.output_func(
                self._msg_sensor_learned(
                    new_snapshot["canonical_name"],
                    sensor_observation.media_kind,
                    created,
                )
            )
            self.event_logger.log(
                "memory_mutation",
                session_id=self.session_id,
                sensor_observation=sensor_observation,
                bundle_id=bundle.bundle_id,
                guessed_label=guessed_label,
                confidence=1.0,
                feedback=feedback,
                mutation_kind="sensor_binding_updated",
                old_record=old_snapshot,
                new_record=new_snapshot,
                notes="sensor_guess_corrected",
            )
            self._emit_active_context(new_snapshot)
            return

        self.event_logger.log(
            "decision",
            session_id=self.session_id,
            sensor_observation=sensor_observation,
            bundle_id=bundle.bundle_id,
            notes="ask_for_sensor_location_label",
        )
        self.output_func(self._msg_sensor_unknown(sensor_observation.media_kind))
        label = self._prompt_label()
        self.event_logger.log(
            "feedback",
            session_id=self.session_id,
            sensor_observation=sensor_observation,
            bundle_id=bundle.bundle_id,
            guessed_label=label,
            notes="user_supplied_label_for_sensor",
        )
        old_snapshot, new_snapshot, created = self.store.bind_sensor_bundle(
            bundle,
            sensor_observation,
            label,
        )
        self.output_func(
            self._msg_sensor_learned(
                new_snapshot["canonical_name"],
                sensor_observation.media_kind,
                created,
            )
        )
        self.event_logger.log(
            "memory_mutation",
            session_id=self.session_id,
            sensor_observation=sensor_observation,
            bundle_id=bundle.bundle_id,
            guessed_label=label,
            mutation_kind="sensor_binding_created",
            old_record=old_snapshot,
            new_record=new_snapshot,
            notes="sensor_learned",
        )
        self._emit_active_context(new_snapshot)

    # -- main loop ---------------------------------------------------

    def run(self) -> None:
        """Talk until the user leaves. Every question can be cancelled or quit."""
        self.output_func(_WELCOME_QUIET if self.quiet else _WELCOME_BANNER)
        if not self.quiet:
            known = len(self.store.inspect_models())
            self.output_func(
                f"\nMemory: {self.store.path} ({_count(known, 'place') if known else 'empty'})"
            )
        self.event_logger.log("session_start", session_id=self.session_id, notes="agent_online")
        while True:
            try:
                raw = self.input_func(self._observation_prompt)
                self.store.reload_if_changed()
                self._handle_line(raw)
            except _Cancelled:
                self.output_func(self._msg_cancelled())
            except _QuitRequested:
                self._close_session("user_quit")
                return
            except EOFError:
                self._close_session("eof")
                return
            except KeyboardInterrupt:
                self.output_func("")
                self._close_session("interrupted")
                return

    def _handle_line(self, raw: str) -> None:
        stripped = raw.strip()
        word, _, remainder = stripped.partition(" ")
        word, remainder = word.lower(), remainder.strip()
        if word in _QUIT_WORDS and not remainder:
            raise _QuitRequested
        with_argument: dict[str, Callable[[str], None]] = {
            "sense": self._handle_sensor_input,
            "forget": self._handle_forget,
            "why": self._handle_why,
            "context": self._handle_context_query,
        }
        if word in with_argument:
            with_argument[word](remainder)
            return
        plain: dict[str, Callable[[], None]] = {
            "help": lambda: self.output_func(_HELP_TEXT),
            "?": lambda: self.output_func(_HELP_TEXT),
            "inspect": lambda: self.output_func(self._format_inspect()),
            "reset": self._handle_reset,
            "rename": self._handle_rename,
            "alias": self._handle_alias,
            "contain": lambda: self._handle_location_relation(
                relation_kind="contains",
                source_prompt=self._contain_parent_prompt,
                target_prompt=self._contain_child_prompt,
                mutation_kind="location_containment_added",
                notes="contain_command",
            ),
            "overlap": lambda: self._handle_location_relation(
                relation_kind="overlaps",
                source_prompt=self._overlap_first_prompt,
                target_prompt=self._overlap_second_prompt,
                mutation_kind="location_overlap_added",
                notes="overlap_command",
            ),
            "unlink": self._handle_unlink,
            "concept": self._handle_concept_create,
            "relate": self._handle_relate,
            "concepts": lambda: self.output_func(self._format_concepts_inspect()),
        }
        if word in plain and not remainder:
            plain[word]()
            return
        if not stripped and not self.quiet:
            return
        try:
            observation = NormalizedObservation.parse(raw)
        except ObservationError as exc:
            self.output_func(self._msg_invalid_observation(stripped, str(exc)))
            return
        self._observations_this_session += 1
        self._last_observation = observation
        self._handle_observation(observation)

    def _handle_observation(self, observation: NormalizedObservation) -> None:
        self.event_logger.log("observation", session_id=self.session_id, observation=observation)
        model, confidence = self.store.find_nearest(observation)

        if model is not None and confidence >= self.store.guess_threshold:
            guess_snapshot = self.store.snapshot_location(model)
            guessed_label = guess_snapshot["canonical_name"]
            self.output_func(self._msg_guess(guessed_label, confidence))
            self.event_logger.log(
                "decision",
                session_id=self.session_id,
                observation=observation,
                guessed_label=guessed_label,
                confidence=confidence,
                notes="guess_known_location",
            )
            feedback = self._prompt_feedback()
            self.event_logger.log(
                "feedback",
                session_id=self.session_id,
                observation=observation,
                guessed_label=guessed_label,
                confidence=confidence,
                feedback=feedback,
            )
            if feedback == 1:
                if self.store.is_outlier(model, observation.value):
                    proto_value = model.prototype if model.prototype is not None else 0.0
                    self.output_func(self._msg_outlier_warning(guessed_label, proto_value))
                    merge_ok = self._prompt_feedback()
                    if merge_ok != 1:
                        self._correct_guesses += 1
                        msg = self._msg_correct_confirmed()
                        if msg:
                            self.output_func(msg)
                        return

                old_model, new_model = self.store.record_correct_guess(
                    observation,
                    matched_model=model,
                )
                self._correct_guesses += 1
                self._observations_merged += 1
                msg = self._msg_correct_confirmed()
                if msg:
                    self.output_func(msg)
                self.event_logger.log(
                    "memory_mutation",
                    session_id=self.session_id,
                    observation=observation,
                    guessed_label=guessed_label,
                    confidence=confidence,
                    feedback=feedback,
                    mutation_kind="merge_observation",
                    old_record=self.store.snapshot_location(old_model),
                    new_record=self.store.snapshot_location(new_model),
                    notes="correct_guess_merged",
                )
                self._emit_active_context(self.store.snapshot_location(new_model))
                return

            self.output_func(self._msg_ask_wrong())
            self._correct_wrong_guess(observation, model, guessed_label, confidence)
            return

        if model is not None and confidence > 0.0:
            guess_snapshot = self.store.snapshot_location(model)
            guessed_label = guess_snapshot["canonical_name"]
            self.output_func(self._msg_uncertain_guess(guessed_label, confidence))
            self.event_logger.log(
                "decision",
                session_id=self.session_id,
                observation=observation,
                guessed_label=guessed_label,
                confidence=confidence,
                notes="uncertain_guess",
            )
            feedback = self._prompt_feedback()
            self.event_logger.log(
                "feedback",
                session_id=self.session_id,
                observation=observation,
                guessed_label=guessed_label,
                confidence=confidence,
                feedback=feedback,
            )
            if feedback == 1:
                old_model, new_model = self.store.record_correct_guess(
                    observation,
                    matched_model=model,
                )
                self._correct_guesses += 1
                self._observations_merged += 1
                msg = self._msg_correct_confirmed()
                if msg:
                    self.output_func(msg)
                self.event_logger.log(
                    "memory_mutation",
                    session_id=self.session_id,
                    observation=observation,
                    guessed_label=guessed_label,
                    confidence=confidence,
                    feedback=feedback,
                    mutation_kind="merge_observation",
                    old_record=self.store.snapshot_location(old_model),
                    new_record=self.store.snapshot_location(new_model),
                    notes="uncertain_guess_confirmed_merged",
                )
                self._emit_active_context(self.store.snapshot_location(new_model))
                return

            self.output_func(self._msg_ask_wrong())
            self._correct_wrong_guess(observation, model, guessed_label, confidence)
            return

        self.event_logger.log(
            "decision",
            session_id=self.session_id,
            observation=observation,
            confidence=confidence,
            notes="ask_for_location_label",
        )
        self.output_func(self._msg_ask_unknown())
        label = self._prompt_place_name(observation)
        self.event_logger.log(
            "feedback",
            session_id=self.session_id,
            observation=observation,
            guessed_label=label,
            confidence=confidence,
            notes="user_supplied_label",
        )
        self._learn_named_place(observation, label, confidence)

    def _correct_wrong_guess(
        self,
        observation: NormalizedObservation,
        guessed_model: LocationModel,
        guessed_label: str,
        confidence: float,
    ) -> None:
        """File the observation where the user says it belongs.

        A known name means that place. A new name is either a new place or a
        better name for the guessed one, and only the user can say which.
        """
        old_snapshot = self.store.snapshot_location(guessed_model)
        name = self._prompt_place_name(observation)
        rename = self.store.lookup_by_label_name(name) is None and (
            self._prompt_choice(self._new_or_rename_prompt(name, guessed_label), ("new", "rename"))
            == "rename"
        )
        if rename:
            _, new_snapshot = self.store.correct_location(
                observation, name, matched_model=guessed_model
            )
            message = self._msg_corrected(guessed_label, new_snapshot["canonical_name"])
        else:
            new_snapshot, created = self.store.reassign_observation(
                observation, name, guessed_model
            )
            if created:
                self._locations_learned += 1
            guessed_now = self.store.snapshot_location(guessed_model.location_id)
            message = self._msg_reassigned(
                observation.value,
                guessed_label,
                new_snapshot["canonical_name"],
                still_known=guessed_now["span_min"] is not None,
            )
        self._wrong_guesses += 1
        if message:
            self.output_func(message)
        self.event_logger.log(
            "memory_mutation",
            session_id=self.session_id,
            observation=observation,
            guessed_label=guessed_label,
            confidence=confidence,
            feedback=0,
            mutation_kind="label_correction" if rename else "observation_reassigned",
            old_record=old_snapshot,
            new_record=new_snapshot,
            notes="wrong_guess_relabel" if rename else "wrong_guess_reassigned",
        )
        self._emit_active_context(new_snapshot)

    def _prompt_place_name(self, observation: NormalizedObservation) -> str:
        """Ask what a place is called; double-check a known place that seems too far away."""
        while True:
            name = normalize_label_name(self._prompt_label())
            resolved = self.store.lookup_by_label_name(name)
            if resolved is None or not self.store.is_outlier(resolved[0], observation.value):
                return name
            known_as = resolved[1].canonical_name
            self.output_func(self._msg_outlier_warning(known_as, resolved[0].prototype or 0.0))
            if self._prompt_feedback() == 1:
                return name

    def _learn_named_place(
        self, observation: NormalizedObservation, name: str, confidence: float
    ) -> None:
        if self.store.lookup_by_label_name(name) is None:
            _, model = self.store.learn_location(observation, name)
            old_snapshot = None
            snapshot = self.store.snapshot_location(model)
            self._locations_learned += 1
            message = self._msg_learned(observation.value, snapshot["canonical_name"])
        else:
            old_snapshot = self.store.snapshot_location(name)
            _, model = self.store.reinforce_named_location(observation, name)
            snapshot = self.store.snapshot_location(model)
            self._observations_merged += 1
            message = self._msg_reused(observation.value, snapshot["canonical_name"])
        if message:
            self.output_func(message)
        self.event_logger.log(
            "memory_mutation",
            session_id=self.session_id,
            observation=observation,
            confidence=confidence,
            mutation_kind="model_created" if old_snapshot is None else "merge_observation",
            old_record=old_snapshot,
            new_record=snapshot,
            notes="new_location_learned" if old_snapshot is None else "existing_label_reused",
        )
        self._emit_active_context(snapshot)

    def _ask(self, prompt: str) -> str:
        answer = self.input_func(prompt).strip()
        if answer.lower() in _QUIT_WORDS:
            raise _QuitRequested
        if answer.lower() == "cancel":
            raise _Cancelled
        return answer

    def _prompt_yes_no(self, prompt: str) -> bool:
        while True:
            answer = self._ask(prompt).lower()
            if answer in {"1", "yes", "y"}:
                return True
            if answer in {"0", "no", "n"}:
                return False
            self.output_func(self._msg_invalid_feedback())

    def _prompt_feedback(self) -> int:
        return int(self._prompt_yes_no(self._feedback_prompt))

    def _prompt_choice(self, prompt: str, choices: tuple[str, ...]) -> str:
        while True:
            answer = self._ask(prompt).lower()
            matches = [choice for choice in choices if answer and choice.startswith(answer)]
            if len(matches) == 1:
                return matches[0]
            self.output_func(f"Please type {' or '.join(choices)}, or 'cancel'.")

    def _prompt_text(self, prompt: str, *, empty: str = "label cannot be empty") -> str:
        while True:
            answer = self._ask(prompt)
            if answer:
                return answer
            self.output_func(empty if self.quiet else "Please type something, or 'cancel'.")

    def _prompt_label(self) -> str:
        return self._prompt_text(self._label_prompt)

    def _emit_active_context(self, snapshot: dict[str, object]) -> None:
        raw_names = snapshot.get("active_context", [])
        if not isinstance(raw_names, list):
            return
        names = [str(name) for name in raw_names if str(name)]
        if len(names) <= 1:
            return
        self.output_func(self._msg_active_context(names))

    def _close_session(self, note: str) -> None:
        self.event_logger.log("session_end", session_id=self.session_id, notes=note)
        if not self.quiet:
            self.output_func(
                f"\nThis session: {_count(self._observations_this_session, 'reading')}, "
                f"{_count(self._locations_learned, 'new place')}, "
                f"{_count(self._correct_guesses, 'right guess', 'right guesses')}, "
                f"{_count(self._wrong_guesses, 'wrong guess', 'wrong guesses')}."
            )
            self.output_func(f"Everything I know is saved in {self.store.path}")
        self.output_func("goodbye")


def _count(number: int, singular: str, plural: str | None = None) -> str:
    return f"{number} {singular if number == 1 else plural or singular + 's'}"


def _place_facts(model: dict[str, Any]) -> list[str]:
    """What is known about one place, in words."""
    facts = []
    if model["observation_count"]:
        low, high = model["span_min"], model["span_max"]
        brightness = f"{low:g}" if low == high else f"{low:g} to {high:g}"
        facts.append(
            f"brightness {brightness} (from {_count(model['observation_count'], 'example')})"
        )
    if model["sensor_binding_count"]:
        facts.append(f"recognized from {_count(model['sensor_binding_count'], 'file')}")
    if model["guess_count"]:
        facts.append(
            f"I guessed it {_count(model['guess_count'], 'time')} "
            f"and was right {_count(model['correct_count'], 'time')}"
        )
    for key, words in (
        ("aliases", "also called"),
        ("contained_by", "inside"),
        ("contains", "contains"),
        ("overlaps", "overlaps"),
    ):
        if model[key]:
            facts.append(f"{words} {', '.join(model[key])}")
    return facts
