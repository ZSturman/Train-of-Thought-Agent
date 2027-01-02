"""What the page can ask the agent to do.

``respond`` takes and returns JSON text, so the local web server and the
in-browser demo (Python compiled to WebAssembly) share exactly this code.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from location_agent import __version__
from location_agent.agent import Agent
from location_agent.logging import EventLogger
from location_agent.memory import MemoryFileError
from location_agent.models import (
    SCHEMA_VERSION,
    EvidenceRecord,
    NormalizedObservation,
    ObservationBundle,
)

MAX_NAME_LENGTH = 80


class RequestError(ValueError):
    """The page asked for something that cannot be done; the message is shown to the user."""


def respond(agent: Agent, action: str, body: str) -> tuple[int, str]:
    """Run one action. Returns an HTTP-style status and a JSON document."""
    handler = _ACTIONS.get(action)
    if handler is None:
        return 404, json.dumps({"error": f"unknown action: {action}"})
    try:
        payload = json.loads(body or "{}")
        if not isinstance(payload, dict):
            raise RequestError("expected a JSON object")
        result = handler(agent, payload)
        return 200, json.dumps({"result": result, "memory": describe_memory(agent)})
    except MemoryFileError as exc:
        return 500, json.dumps({"error": f"{exc.reason}. File: {exc.path}"})
    except KeyError:
        return 404, json.dumps({"error": "That place is no longer in memory. Ask me again."})
    except ValueError as exc:
        message = str(exc)
        return 400, json.dumps({"error": f"{message[:1].upper()}{message[1:]}"})


def describe_memory(agent: Agent) -> dict[str, Any]:
    """Everything the page draws, in plain names."""
    snapshot = agent.inspect()
    places = []
    for place in snapshot["locations"]:
        model = agent.store.lookup_by_id(place["location_id"])
        places.append(
            {
                "id": place["location_id"],
                "name": place["canonical_name"],
                "aliases": place["aliases"],
                "examples": sorted(model.observation_values) if model is not None else [],
                "low": place["span_min"],
                "high": place["span_max"],
                "guesses": place["guess_count"],
                "right": place["correct_count"],
                "files": place["sensor_binding_count"],
                "inside": place["contained_by"],
                "contains": place["contains"],
                "overlaps": place["overlaps"],
            }
        )
    places.sort(key=lambda place: (place["low"] is None, place["low"], place["name"].casefold()))
    return {"places": places, "tolerance": snapshot["tolerance"], "version": __version__}


def open_browser_agent(folder: str, saved_memory: str | None) -> tuple[Agent, bool]:
    """Start the demo's agent, restoring what this browser saved earlier.

    Returns the agent and whether the saved memory could be used.
    """
    path = Path(folder) / "location_memory.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if saved_memory:
        path.write_text(saved_memory, encoding="utf-8")
        try:
            return Agent(runtime_dir=folder, logger=EventLogger(None)), True
        except MemoryFileError:
            path.unlink()
    return Agent(runtime_dir=folder, logger=EventLogger(None)), not saved_memory


def prepare_browser_import(folder: str, contents: str) -> tuple[Agent | None, str]:
    """Read an exported memory in a staging folder. Return its view or an error."""
    try:
        payload = json.loads(contents)
        json.dumps(payload, allow_nan=False)
    except (ValueError, RecursionError):
        return None, "This file is not readable JSON. Choose a downloaded memory file."
    if not isinstance(payload, dict) or type(payload.get("schema_version")) is not int:
        return None, "This is not a Train of Thought Agent memory file."
    if payload["schema_version"] > SCHEMA_VERSION:
        return None, "This memory was saved by a newer version of Train of Thought Agent."
    if payload["schema_version"] < SCHEMA_VERSION:
        return None, "Open this older memory with tot ui and download it again before restoring it."
    sections = (
        "confidence_policy",
        "location_models",
        "label_nodes",
        "concept_nodes",
        "graph_edges",
        "sensor_bindings",
        "evidence_records",
        "observation_bundles",
    )
    if any(not isinstance(payload.get(section), dict) for section in sections):
        return None, "This memory file is missing data or is damaged."

    path = Path(folder) / "location_memory.json"
    try:
        # These records are read later, when a place or its sensor evidence is used.
        for record in payload["evidence_records"].values():
            EvidenceRecord.from_dict(record)
        for bundle in payload["observation_bundles"].values():
            ObservationBundle.from_dict(bundle)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        agent = Agent(runtime_dir=folder, logger=EventLogger(None))
        view = json.dumps(describe_memory(agent), allow_nan=False)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        return None, "This memory file is damaged and could not be restored."
    return agent, view


def _text(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RequestError("Please type a name")
    if len(value.strip()) > MAX_NAME_LENGTH:
        raise RequestError(f"Please use a name of up to {MAX_NAME_LENGTH} characters")
    return " ".join(value.split())


def _brightness(payload: dict[str, Any]) -> float:
    return NormalizedObservation.parse(str(payload.get("value", ""))).value


def _look(agent: Agent, payload: dict[str, Any]) -> dict[str, Any]:
    explanation = agent.explain_scalar(_brightness(payload))
    best = explanation["candidates"][0] if explanation["candidates"] else None
    guess = best if explanation["verdict"] != "unknown" else None
    inside: list[str] = []
    if guess is not None:
        place = agent.store.snapshot_location(guess["location_id"])
        inside = [name for name in place["active_context"] if name != guess["label"]]
    return {
        "value": explanation["value"],
        "verdict": explanation["verdict"],
        "reason": explanation["reason"],
        "guess": None
        if guess is None
        else {
            "id": guess["location_id"],
            "name": guess["label"],
            "confidence": guess["confidence"],
        },
        "inside": inside,
    }


def _stretch(before: dict[str, Any] | None, after: dict[str, Any], tolerance: float) -> str | None:
    """Warn when one far-away example makes a place cover much more than was taught."""
    if before is None or before["span_min"] is None:
        return None
    grew = max(before["span_min"] - after["span_min"], after["span_max"] - before["span_max"])
    if grew <= 3 * tolerance:
        return None
    return (
        f"{after['canonical_name']} now covers everything from {after['span_min']:g} to "
        f"{after['span_max']:g}, so I will guess it for any brightness in between."
    )


def _known(agent: Agent, name: str) -> dict[str, Any] | None:
    resolved = agent.store.lookup_by_label_name(name)
    return None if resolved is None else agent.store.snapshot_location(resolved[0])


def _teach(agent: Agent, payload: dict[str, Any]) -> dict[str, Any]:
    name = _text(payload, "name")
    before = _known(agent, name)
    learned = agent.learn_scalar(_brightness(payload), name)
    return {
        "name": learned.label,
        "created": learned.created,
        "note": _stretch(before, learned.snapshot, agent.store.tolerance),
    }


def _confirm(agent: Agent, payload: dict[str, Any]) -> dict[str, Any]:
    snapshot = agent.confirm_scalar(_brightness(payload), str(payload.get("id", "")))
    return {"name": snapshot["canonical_name"]}


def _correct(agent: Agent, payload: dict[str, Any]) -> dict[str, Any]:
    name = _text(payload, "name")
    same_place = payload.get("same_place") is True
    guessed_id = str(payload.get("id", ""))
    before = None if same_place else _known(agent, name)
    snapshot = agent.correct_scalar(_brightness(payload), guessed_id, name, same_place=same_place)
    note = _stretch(before, snapshot, agent.store.tolerance)
    guessed = agent.store.snapshot_location(guessed_id)
    if guessed["span_min"] is None:
        note = (
            f"That was my only example of {guessed['canonical_name']}. "
            "Show it to me again so I can recognize it."
        )
    return {"name": snapshot["canonical_name"], "note": note}


def _rename(agent: Agent, payload: dict[str, Any]) -> dict[str, Any]:
    snapshot = agent.rename(_text(payload, "place"), _text(payload, "name"))
    return {"name": snapshot["canonical_name"]}


def _put_inside(agent: Agent, payload: dict[str, Any]) -> dict[str, Any]:
    place, container = _text(payload, "place"), _text(payload, "container")
    if payload.get("remove") is True:
        return {"removed": agent.unrelate(container, place)}
    return {"created": agent.relate(container, place, "contains")}


def _forget(agent: Agent, payload: dict[str, Any]) -> dict[str, Any]:
    return {"name": agent.forget(_text(payload, "place"))["canonical_name"]}


def _reset(agent: Agent, _payload: dict[str, Any]) -> dict[str, Any]:
    return {"forgotten": agent.reset()}


def _state(_agent: Agent, _payload: dict[str, Any]) -> dict[str, Any]:
    return {}


_ACTIONS: dict[str, Callable[[Agent, dict[str, Any]], dict[str, Any]]] = {
    "state": _state,
    "look": _look,
    "teach": _teach,
    "confirm": _confirm,
    "correct": _correct,
    "rename": _rename,
    "put-inside": _put_inside,
    "forget": _forget,
    "reset": _reset,
}
