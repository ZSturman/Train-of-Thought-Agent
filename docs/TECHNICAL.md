# Technical Notes

How the agent works inside, for people who want to change it or build on it.

## At a glance

| Area | Current value |
| --- | --- |
| Package | `tot-agent`, imported as `location_agent`, Python 3.10+ |
| Dependencies | None for the library, terminal and visual version. The web service adds FastAPI |
| Memory format | JSON, schema version 7 |
| Research phase | Phase 8, Modality-Neutral Observation Bundle |

## How it decides

For a brightness `v`, every place with at least one example gets a distance: 0 if `v` is inside the place's range (its lowest to highest example), otherwise the gap to the nearer end.

- **Confidence** falls in a straight line from 100% at distance 0 to 50% at the tolerance, 0.05. Beyond that it is 0. Each confirmed guess of a place adds 5 points, up to 40.
- **The closest place wins.** If two are equally close, the one with the nearest single example wins, then the one with the narrower range. Confirmations never let a farther place win, so they cannot override a correction.
- **The answer** is a firm guess from 60% confidence, an unsure guess below that, and "I don't know" at 0.

`Agent.explain_scalar()` returns these numbers for any value.

**Corrections** move the value to the right place. If the wrongly guessed place had that exact value as an example, it is withdrawn there. Nothing else about that place changes. Every teaching, confirmation and correction is kept as an evidence record.

## The three front ends

```text
tot          session.py ──────────────┐
tot ui       ui/server.py ─┐          ├─ memory.py ─ location_memory.json
browser demo (Pyodide) ────┴ ui/service.py ─ agent.py ┘
HTTP API     api.py ───────────────────────── agent.py
```

The visual version is one static page (`ui/static`). With `tot ui` it talks to a small server from the standard library that listens on `127.0.0.1` only, checks the `Host` header, and requires a custom header that other websites can't send. In the [public demo](https://zsturman.github.io/Train-of-Thought-Agent/) the same page loads this Python package into the browser with [Pyodide](https://pyodide.org) and keeps the memory in the browser's storage, so there is no server to run or trust. `scripts/build_demo.py` builds it.

## Files given to `sense`

```text
sense photo.jpg -> ImageAdapter.observe() -> ObservationBundle -> MemoryStore.bind_sensor_bundle()
```

Recognition uses the file's SHA-256 fingerprint, so only the exact same file matches. The `ObservationBundle` around it is the shared input shape that later phases will fill with image regions and features.

## ObservationBundle

`ObservationBundle` is the shared transformed input shape for future sensors. It currently includes:

| Field | Purpose |
| --- | --- |
| `bundle_id` | Stable id for the transformed observation. |
| `timestamp` | Creation time for the bundle. |
| `adapter_id` | The adapter that produced the bundle. |
| `modality` | Input type, such as `image`. |
| `reference_frame` | Optional frame context for later pose-aware sensing. |
| `pose_estimate` | Optional pose estimate. |
| `motion_estimate` | Optional motion estimate. |
| `sensor_origin` | Optional source path or source identity. |
| `regions` | Region descriptors, currently placeholders for Phase 9. |
| `primitive_features` | Low-level percept features, currently placeholders for Phase 9. |
| `concept_candidates` | Candidate concept labels, currently placeholders. |
| `raw_refs` | References back to raw input files or samples. |
| `provenance` | Source marker, limited to `user` or `sensor`. |

The current concrete adapter is `ImageAdapter`, which wraps local file input into this shape. Additional adapters are planned in later phases.

## The memory file

`location_memory.json` contains `location_models`, `label_nodes`, `concept_nodes`, `graph_edges`, `sensor_bindings`, `evidence_records`, `observation_bundles` and `confidence_policy`. The format is described in [`schemas/runtime_memory.v7.schema.json`](../schemas/runtime_memory.v7.schema.json). `agent_events.jsonl` next to it is an append-only diary.

- Each save writes a temporary file and then swaps it in, so a crash can't leave half a file.
- Opening a file changes nothing unless it needs converting from an older schema. Then, and before a reset, a dated backup is written first.
- A damaged file, or one from a newer version, is refused and left untouched.

## Project structure

```text
src/location_agent/
  agent.py     the public Agent and AsyncAgent
  memory.py    storage, migrations, matching and every change to memory
  models.py    data classes, validation, sensor adapters
  session.py   the terminal conversation
  cli.py       the tot command
  demo.py      tot demo
  ui/          the visual version
  api.py       the web service
examples/      runnable examples with their expected output
tests/         unit and integration tests; tests/browser drives real browsers
media/         small generated pictures used by tests and examples
scripts/       building the public demo
```

The root continuity documents are part of the project record:

| File | Role |
| --- | --- |
| `CURRENT_PHASE.md` | Active phase guide and validation target. |
| `PROJECT_ROADMAP.md` | Long-range phase plan. |
| `PROJECT_STATE.json` | Machine-readable continuity state. |
| `DECISIONS.md` | Architectural decision record. |
| `VALIDATION.md` | Accepted validation notes and test results. |
| `CHANGELOG.md` | Phase-by-phase implementation history. |
| `MEDIA_PLAN.md` | Cross-phase media ladder and fixture rules. |
| `TODO.md` | Pending work and deferred improvements. |

## Constraints

- What is remembered comes only from people and sensors, never from text a language model generated.
- One program should write to a memory folder at a time. Within a program, `Agent` is safe to share between threads.
- Matching compares a value with every place, which is fast for thousands of places but not meant for millions.

## More

- [Python library and web service](api.md)
- [Design decisions](../DECISIONS.md), [validation history](../VALIDATION.md) and [research roadmap](../PROJECT_ROADMAP.md)
- [Media plan](../MEDIA_PLAN.md) and [media fixtures](../media/README.md)
