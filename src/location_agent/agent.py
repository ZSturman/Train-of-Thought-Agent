"""High-level programmatic facade over `MemoryStore` + `EventLogger` + adapters.

`Agent` is the single entry point recommended for SDK consumers (the HTTP
API and the browser interface both build on it). It wraps storage, logging,
and sensor-adapter discovery so callers do not need to wire three objects
together. One `Agent` may be shared between threads.

`AsyncAgent` is a thin async wrapper over `Agent` for use in FastAPI
workers and other async callers. All blocking operations are offloaded
to the default thread executor via :func:`asyncio.to_thread`.

The interactive CLI loop (`SessionController`) is deliberately *not*
re-implemented here — it remains the CLI's I/O-coupled driver. For
programmatic use, prefer `Agent` or `AsyncAgent`.

Example
-------
>>> from location_agent import Agent
>>> agent = Agent()
>>> learned = agent.learn_scalar(0.25, "kitchen")
>>> result = agent.recognize_scalar(0.253)
>>> print(result.label, round(result.confidence, 2))
kitchen 0.97
"""

from __future__ import annotations

import asyncio
import functools
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Concatenate, ParamSpec, TypeVar

from location_agent.logging import EventLogger
from location_agent.memory import MemoryStore
from location_agent.models import (
    ImageAdapter,
    LocationModel,
    NormalizedObservation,
    ObservationBundle,
    SensorAdapter,
    SensorObservation,
    SensorObservationError,
)
from location_agent.plugins import load_adapters
from location_agent.storage import MemoryStorage

P = ParamSpec("P")
R = TypeVar("R")


def _exclusive(
    method: Callable[Concatenate[Agent, P], R],
) -> Callable[Concatenate[Agent, P], R]:
    """Run one operation at a time, on the memory as it is on disk right now."""

    @functools.wraps(method)
    def wrapper(self: Agent, /, *args: P.args, **kwargs: P.kwargs) -> R:
        with self._lock:
            self._store.reload_if_changed()
            return method(self, *args, **kwargs)

    return wrapper


@dataclass(frozen=True)
class RecognitionResult:
    """Outcome of a recognition call.

    ``is_known`` is ``True`` when the agent matched an existing learned
    location with confidence ≥ ``store.guess_threshold``; for sensor
    inputs, ``True`` indicates an exact-fingerprint binding match.
    ``context`` names the places the recognized place is inside of.
    """

    is_known: bool
    label: str | None
    confidence: float
    location_id: str | None
    bundle: ObservationBundle | None = None
    context: tuple[str, ...] = ()


@dataclass(frozen=True)
class LearnResult:
    """Outcome of a learn call.

    ``created`` is ``False`` when the label was already known and the
    observation became one more example of that place.
    """

    location_id: str
    label: str
    snapshot: dict[str, Any]
    created: bool = True


class Agent:
    """Programmatic facade for the location-agent SDK.

    Parameters
    ----------
    runtime_dir:
        Directory used for the default `LocalJSONStore` and event log.
        Defaults to ``./runtime``.
    store:
        Optional pre-constructed storage backend. Must satisfy
        `MemoryStorage`. Defaults to a `LocalJSONStore` rooted at
        ``runtime_dir/location_memory.json``.
    logger:
        Optional pre-constructed `EventLogger`. Defaults to one writing
        to ``runtime_dir/agent_events.jsonl``.
    adapters:
        Optional mapping of modality -> `SensorAdapter`. Defaults to the
        built-in `ImageAdapter` plus any registered via the
        ``tot.adapters`` entry-point group.
    session_id:
        Optional session identifier used in event logs.
    """

    def __init__(
        self,
        runtime_dir: Path | str | None = None,
        *,
        store: MemoryStorage | None = None,
        logger: EventLogger | None = None,
        adapters: dict[str, SensorAdapter] | None = None,
        session_id: str | None = None,
    ) -> None:
        runtime_path = Path(runtime_dir) if runtime_dir is not None else Path.cwd() / "runtime"
        self._lock = threading.RLock()
        self._store: MemoryStorage = store or MemoryStore(runtime_path / "location_memory.json")
        self._logger = logger or EventLogger(runtime_path / "agent_events.jsonl")
        if adapters is None:
            adapters = load_adapters()
            adapters.setdefault("image", ImageAdapter())
        self._adapters: dict[str, SensorAdapter] = adapters
        self.session_id = session_id or uuid.uuid4().hex

    # -- accessors -------------------------------------------------------

    @property
    def store(self) -> MemoryStorage:
        return self._store

    @property
    def logger(self) -> EventLogger:
        return self._logger

    @property
    def adapters(self) -> dict[str, SensorAdapter]:
        return dict(self._adapters)

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Save once at the end of the block. Much faster for bulk teaching.

        >>> with agent.batch():
        ...     for value, place in readings:
        ...         agent.learn_scalar(value, place)
        """
        with self._lock:
            self._store.reload_if_changed()
            with self._store.batch():
                yield

    # -- scalar API ------------------------------------------------------

    @_exclusive
    def learn_scalar(self, value: float, label: str) -> LearnResult:
        """Teach the agent that *value* was observed at *label*.

        A new label creates a place. A label (or alias) that is already known
        adds one more example to that place.
        """
        observation = NormalizedObservation.parse(str(value))
        created = self._store.lookup_by_label_name(label) is None
        if created:
            _, model = self._store.learn_location(observation, label)
        else:
            _, model = self._store.reinforce_named_location(observation, label)
        snapshot = self._store.snapshot_location(model)
        self._log_change(
            "model_created" if created else "merge_observation",
            "agent.learn_scalar",
            observation=observation,
            new_record=snapshot,
        )
        return LearnResult(
            location_id=model.location_id,
            label=str(snapshot["canonical_name"]),
            snapshot=snapshot,
            created=created,
        )

    @_exclusive
    def recognize_scalar(self, value: float) -> RecognitionResult:
        """Recognize a scalar observation against learned locations."""
        observation = NormalizedObservation.parse(str(value))
        model, confidence = self._store.find_nearest(observation)
        self._logger.log(
            "observation",
            session_id=self.session_id,
            observation=observation,
            confidence=confidence,
            notes="agent.recognize_scalar",
        )
        if model is None or confidence < self._store.guess_threshold:
            return RecognitionResult(
                is_known=False,
                label=None,
                confidence=confidence,
                location_id=model.location_id if model is not None else None,
            )
        snapshot = self._store.snapshot_location(model)
        return RecognitionResult(
            is_known=True,
            label=str(snapshot["canonical_name"]),
            confidence=confidence,
            location_id=model.location_id,
            context=self._context(snapshot),
        )

    @_exclusive
    def explain_scalar(self, value: float) -> dict[str, Any]:
        """Say what the agent would guess for *value*, and why. Changes nothing.

        ``verdict`` is ``"known"`` (confident enough to guess), ``"unsure"``
        (a place is within tolerance, but the match is weak) or ``"unknown"``.
        ``candidates`` lists every place with an example, best match first.
        """
        observation = NormalizedObservation.parse(str(value))
        candidates = []
        for candidate in self._store.rank_candidates(observation):
            snapshot = self._store.snapshot_location(candidate.model)
            candidates.append(
                {
                    "location_id": candidate.model.location_id,
                    "label": snapshot["canonical_name"],
                    "confidence": candidate.confidence,
                    "distance": round(candidate.distance, 6),
                    "nearest_example": candidate.nearest_example,
                    "span_min": snapshot["span_min"],
                    "span_max": snapshot["span_max"],
                    "example_count": snapshot["observation_count"],
                    "confirmed_guesses": snapshot["correct_count"],
                }
            )
        best = candidates[0] if candidates else None
        tolerance = self._store.tolerance
        if best is None:
            verdict, reason = "unknown", "Nothing has been taught yet."
        elif best["confidence"] <= 0.0:
            verdict = "unknown"
            reason = (
                f"The closest place is {best['label']}, but {observation.value:g} is "
                f"{best['distance']:.3g} away from it and I only accept matches "
                f"within {tolerance:g}."
            )
        else:
            verdict = "known" if best["confidence"] >= self._store.guess_threshold else "unsure"
            if best["distance"] == 0:
                low, high = best["span_min"], best["span_max"]
                reason = (
                    f"You taught me exactly {low:g} for {best['label']}."
                    if low == high
                    else f"{observation.value:g} is inside the range you taught me for "
                    f"{best['label']} ({low:g} to {high:g})."
                )
            else:
                reason = (
                    f"{observation.value:g} is {best['distance']:.3g} away from "
                    f"{best['label']} (closest example {best['nearest_example']:g}); "
                    f"I accept matches within {tolerance:g}."
                )
            if best["confirmed_guesses"]:
                times = best["confirmed_guesses"]
                reason += (
                    f" You have confirmed {best['label']} {times} time{'s' if times != 1 else ''}, "
                    "which raises my confidence."
                )
        return {
            "value": observation.value,
            "verdict": verdict,
            "reason": reason,
            "tolerance": tolerance,
            "guess_threshold": self._store.guess_threshold,
            "candidates": candidates,
        }

    @_exclusive
    def confirm_scalar(self, value: float, location_id: str) -> dict[str, Any]:
        """Confirm a recognition was correct; reinforces the matched model."""
        observation = NormalizedObservation.parse(str(value))
        model = self._require_model(location_id)
        old_snapshot = self._store.snapshot_location(model)
        _, updated = self._store.record_correct_guess(observation, matched_model=model)
        snapshot = self._store.snapshot_location(updated)
        self._log_change(
            "merge_observation",
            "agent.confirm_scalar",
            observation=observation,
            old_record=old_snapshot,
            new_record=snapshot,
        )
        return snapshot

    @_exclusive
    def correct_scalar(
        self, value: float, location_id: str, new_label: str, *, same_place: bool = False
    ) -> dict[str, Any]:
        """Tell the agent its guess of *location_id* was wrong.

        By default *value* is filed under *new_label* — a place it already knows
        or a new one. The wrongly guessed place keeps its name and its other
        examples, but no longer claims this exact value. Pass
        ``same_place=True`` when the guess was the right place under the wrong
        name; the place is then renamed and its old name kept as an alias.

        Returns the place that now holds the observation.
        """
        observation = NormalizedObservation.parse(str(value))
        model = self._require_model(location_id)
        old_snapshot = self._store.snapshot_location(model)
        if same_place:
            _, snapshot = self._store.correct_location(observation, new_label, matched_model=model)
        else:
            snapshot, _ = self._store.reassign_observation(observation, new_label, model)
        self._log_change(
            "label_correction" if same_place else "observation_reassigned",
            "agent.correct_scalar",
            observation=observation,
            old_record=old_snapshot,
            new_record=snapshot,
        )
        return snapshot

    # -- editing what is remembered ---------------------------------------

    @_exclusive
    def rename(self, name: str, new_name: str) -> dict[str, Any]:
        """Rename a place. The old name keeps working as an alias."""
        old_snapshot, snapshot = self._store.rename_label(name, new_name)
        self._log_change(
            "label_renamed", "agent.rename", old_record=old_snapshot, new_record=snapshot
        )
        return snapshot

    @_exclusive
    def add_alias(self, name: str, alias: str) -> dict[str, Any]:
        """Give a place an additional name."""
        old_snapshot, snapshot = self._store.add_alias(name, alias)
        self._log_change(
            "label_alias_added", "agent.add_alias", old_record=old_snapshot, new_record=snapshot
        )
        return snapshot

    @_exclusive
    def relate(self, first: str, second: str, kind: str = "contains") -> bool:
        """Record that *first* ``contains`` or ``overlaps`` *second*.

        Returns ``False`` if that was already known. Raises ``ValueError`` for a
        relation that cannot be true, such as a room containing its own house.
        """
        if kind not in {"contains", "overlaps"}:
            raise ValueError(f"unknown relation {kind!r}: use 'contains' or 'overlaps'")
        edge, created = self._store.link_locations(first, second, relation_kind=kind)
        if edge is None:
            raise ValueError("a place cannot be related to itself")
        if created:
            self._log_change(
                f"location_{'containment' if kind == 'contains' else 'overlap'}_added",
                "agent.relate",
                new_record=edge.to_dict(),
            )
        return created

    @_exclusive
    def unrelate(self, first: str, second: str) -> int:
        """Remove every relation between two places. Returns how many were removed."""
        removed = self._store.unlink_locations(first, second)
        if removed:
            self._log_change("location_relation_removed", f"agent.unrelate: {first}, {second}")
        return removed

    @_exclusive
    def forget(self, name: str) -> dict[str, Any]:
        """Forget one place and everything recorded about it. Returns its last state."""
        snapshot = self._store.forget_location(name)
        self._log_change("location_forgotten", "agent.forget", old_record=snapshot)
        return snapshot

    # -- sensor API ------------------------------------------------------

    @_exclusive
    def sense(self, raw_input: str | Path, modality: str = "image") -> RecognitionResult:
        """Route raw sensor input through the adapter and look up bindings.

        Returns a `RecognitionResult` with ``is_known=False`` if the
        sensor input has not been seen before. The bundle is always
        attached to the result for a following `learn_sensor` call.
        """
        adapter = self._adapters.get(modality)
        if adapter is None:
            raise KeyError(f"no adapter registered for modality {modality!r}")
        bundle = adapter.observe(str(raw_input))
        sensor_obs = self._sensor_observation_from_bundle(adapter, bundle)
        if sensor_obs is None:
            return RecognitionResult(
                is_known=False, label=None, confidence=0.0, location_id=None, bundle=bundle
            )
        recognized = self._store.lookup_sensor_binding(sensor_obs.fingerprint)
        self._logger.log(
            "observation",
            session_id=self.session_id,
            sensor_observation=sensor_obs,
            bundle_id=bundle.bundle_id,
            adapter_id=bundle.adapter_id,
            notes="agent.sense",
        )
        if recognized is None:
            return RecognitionResult(
                is_known=False, label=None, confidence=0.0, location_id=None, bundle=bundle
            )
        _, model, label_node = recognized
        return RecognitionResult(
            is_known=True,
            label=label_node.canonical_name,
            confidence=1.0,
            location_id=model.location_id,
            bundle=bundle,
            context=self._context(self._store.snapshot_location(model)),
        )

    @_exclusive
    def learn_sensor(
        self, bundle: ObservationBundle, label: str, modality: str = "image"
    ) -> dict[str, Any]:
        """Bind *bundle* to *label*, creating a sensor binding entry."""
        adapter = self._adapters.get(modality)
        if adapter is None:
            raise KeyError(f"no adapter registered for modality {modality!r}")
        sensor_obs = self._sensor_observation_from_bundle(adapter, bundle)
        if sensor_obs is None:
            raise SensorObservationError("could not derive sensor observation from bundle")
        old_snapshot, snapshot, _ = self._store.bind_sensor_bundle(bundle, sensor_obs, label)
        self._log_change(
            "sensor_binding_created" if old_snapshot is None else "sensor_binding_updated",
            "agent.learn_sensor",
            sensor_observation=sensor_obs,
            old_record=old_snapshot,
            new_record=snapshot,
        )
        return snapshot

    # -- inspection / lifecycle -----------------------------------------

    @_exclusive
    def inspect(self) -> dict[str, Any]:
        """Return a JSON-serializable snapshot of learned state."""
        return {
            "session_id": self.session_id,
            "guess_threshold": self._store.guess_threshold,
            "tolerance": self._store.tolerance,
            "locations": self._store.inspect_models(),
            "adapters": sorted(self._adapters.keys()),
        }

    @_exclusive
    def reset(self) -> int:
        """Clear all learned location memory. Returns count of cleared models.

        The local store keeps the previous memory as a dated backup file.
        """
        count = self._store.reset_memory()
        self._log_change("memory_reset", f"agent.reset: {count} places")
        return count

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _context(snapshot: dict[str, Any]) -> tuple[str, ...]:
        own_name = snapshot["canonical_name"]
        return tuple(name for name in snapshot["active_context"] if name != own_name)

    def _require_model(self, location_id: str) -> LocationModel:
        model = self._store.lookup_by_id(location_id)
        if model is None:
            raise KeyError(f"unknown location_id: {location_id}")
        return model

    def _log_change(self, mutation_kind: str, notes: str, **details: Any) -> None:
        self._logger.log(
            "memory_mutation",
            session_id=self.session_id,
            mutation_kind=mutation_kind,
            notes=notes,
            **details,
        )

    @staticmethod
    def _sensor_observation_from_bundle(
        adapter: SensorAdapter, bundle: ObservationBundle
    ) -> SensorObservation | None:
        helper = getattr(adapter, "sensor_observation_from_bundle", None)
        if helper is None:
            return None
        result = helper(bundle)
        return result if isinstance(result, SensorObservation) else None


class AsyncAgent:
    """Thin async wrapper over :class:`Agent` for FastAPI workers and async callers.

    All blocking :class:`Agent` methods are offloaded to the default thread
    executor via :func:`asyncio.to_thread`, keeping the synchronous ``Agent``
    intact for CLI and notebook use.

    Parameters
    ----------
    runtime_dir, store, logger, adapters, session_id:
        Forwarded to :class:`Agent` when *agent* is not supplied.
    agent:
        Optional pre-constructed :class:`Agent`. When supplied, the other
        constructor parameters are ignored.
    """

    def __init__(
        self,
        runtime_dir: Path | str | None = None,
        *,
        store: MemoryStorage | None = None,
        logger: EventLogger | None = None,
        adapters: dict[str, SensorAdapter] | None = None,
        session_id: str | None = None,
        agent: Agent | None = None,
    ) -> None:
        if agent is not None:
            self._agent = agent
        else:
            self._agent = Agent(
                runtime_dir,
                store=store,
                logger=logger,
                adapters=adapters,
                session_id=session_id,
            )

    @property
    def agent(self) -> Agent:
        return self._agent

    async def learn_scalar(self, value: float, label: str) -> LearnResult:
        return await asyncio.to_thread(self._agent.learn_scalar, value, label)

    async def recognize_scalar(self, value: float) -> RecognitionResult:
        return await asyncio.to_thread(self._agent.recognize_scalar, value)

    async def confirm_scalar(self, value: float, location_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._agent.confirm_scalar, value, location_id)

    async def correct_scalar(
        self, value: float, location_id: str, new_label: str, *, same_place: bool = False
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._agent.correct_scalar, value, location_id, new_label, same_place=same_place
        )

    async def explain_scalar(self, value: float) -> dict[str, Any]:
        return await asyncio.to_thread(self._agent.explain_scalar, value)

    async def rename(self, name: str, new_name: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._agent.rename, name, new_name)

    async def add_alias(self, name: str, alias: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._agent.add_alias, name, alias)

    async def relate(self, first: str, second: str, kind: str = "contains") -> bool:
        return await asyncio.to_thread(self._agent.relate, first, second, kind)

    async def unrelate(self, first: str, second: str) -> int:
        return await asyncio.to_thread(self._agent.unrelate, first, second)

    async def forget(self, name: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._agent.forget, name)

    async def sense(self, raw_input: str | Path, modality: str = "image") -> RecognitionResult:
        return await asyncio.to_thread(self._agent.sense, raw_input, modality)

    async def learn_sensor(
        self, bundle: ObservationBundle, label: str, modality: str = "image"
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._agent.learn_sensor, bundle, label, modality)

    async def inspect(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._agent.inspect)

    async def reset(self) -> int:
        return await asyncio.to_thread(self._agent.reset)
