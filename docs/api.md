# Python library and web service

The first part covers using the agent from [Python](#python-library) and from [other programs over HTTP](#http-api). The rest defines which names are public and when they may change.

## Python library

```python
from location_agent import Agent

agent = Agent(runtime_dir="my-agent")
```

`value` is always a number from 0 to 1. Anything else raises `ObservationError`.

| Call | What it does |
| --- | --- |
| `learn_scalar(value, label)` | Teach a place, or add an example to one it knows (`.created` says which) |
| `recognize_scalar(value)` | Guess. `.is_known`, `.label`, `.confidence`, `.location_id`, and `.context` (what the place is inside of) |
| `confirm_scalar(value, location_id)` | "Yes, that's right" |
| `correct_scalar(value, location_id, new_label)` | "No, it's `new_label`". Known and new places both work |
| `correct_scalar(…, same_place=True)` | "Right place, wrong name": renames it |
| `explain_scalar(value)` | The reason for a guess and every candidate. Changes nothing |
| `rename`, `add_alias`, `forget` | Repair one place, by name |
| `relate(first, second, "contains")`, `unrelate` | Say how places fit together (`"overlaps"` also works) |
| `sense(path)`, `learn_sensor(bundle, label)` | Recognize and learn an exact file |
| `inspect()` | Everything it knows, ready for `json.dumps` |
| `reset()` | Forget everything. A dated backup is kept |

- Wrap many changes in `with agent.batch():` to write the file once.
- One `Agent` can be shared between threads. Several programs can read the same folder, and each picks up the others' changes, but let only one program write at a time.
- `AsyncAgent` has the same methods for `await`.
- A memory file that can't be read raises `MemoryFileError`, with the file in `.path`, and is left untouched.

## HTTP API

The same agent as a web service, for programs in any language:

```bash
pip install "tot-agent[api]"
export TOT_API_KEY="choose-a-long-secret"
uvicorn location_agent.api:app --port 8700
```

On Windows PowerShell, set the key with `$env:TOT_API_KEY = "choose-a-long-secret"`. In another terminal:

```bash
curl -X POST http://127.0.0.1:8700/learn \
  -H "X-API-Key: choose-a-long-secret" -H "Content-Type: application/json" \
  -d '{"value": 0.25, "label": "kitchen"}'

curl -X POST http://127.0.0.1:8700/recognize \
  -H "X-API-Key: choose-a-long-secret" -H "Content-Type: application/json" \
  -d '{"value": 0.253}'
```

The second one answers with the place, for example:

```json
{"is_known": true, "label": "kitchen", "confidence": 0.97, "location_id": "loc-…", "context": []}
```

Every endpoint is listed at <http://127.0.0.1:8700/docs> while it runs, and in [`openapi.json`](openapi.json).

| Setting | Meaning |
| --- | --- |
| `TOT_API_KEY` | Required. Clients send it in the `X-API-Key` header |
| `TOT_RUNTIME_DIR` | Memory folder (default `./runtime`) |
| `TOT_STORAGE_BACKEND` | `local` (default) or `firestore`, which needs `tot-agent[firestore]` |
| `TOT_TENANT_ID`, `TOT_GCP_PROJECT` | Firestore only: default tenant and Google Cloud project |

The repository also has a `Dockerfile` for the same service:

```bash
docker build --tag tot-agent .
docker run --publish 8700:8080 --env TOT_API_KEY="choose-a-long-secret" --volume tot-memory:/app/runtime tot-agent
```

Before you put it on the internet: use HTTPS, keep the key on your own server and out of web pages and apps, and note that anyone with the key can name any tenant in the `X-Tenant-ID` header. With local storage, run a single worker process. The Firestore backend is tested against Google's emulator, not against the live service, so treat it as experimental.

## Stability promise

Anything listed under *Public surface* follows [Semantic Versioning](https://semver.org/).

### Public surface

The following names — and only these — are guaranteed by SemVer:

```python
from location_agent import (
    Agent,
    LearnResult,
    RecognitionResult,
    MemoryStorage,
    MemoryStore,
    LocalJSONStore,
    EventLogger,
    SensorAdapter,
    SensorObservation,
    ImageAdapter,
    ObservationBundle,
    RegionDescriptor,
    load_adapters,
    ObservationError,
    LabelNameError,
    SensorObservationError,
    LabelConflictError,
    LabelLookupError,
    MemoryFileError,
    AsyncAgent,
)
```

The exported names are the single source of truth in [`location_agent/__init__.py`](../src/location_agent/__init__.py) under `__all__`. The package's `__version__` is also part of the public API.

### What stability means

For these names, between minor versions we will not:

- Remove a public name.
- Remove a method, property, or constructor parameter.
- Add a required positional parameter.
- Tighten an input type or loosen a return type in a way that breaks existing callers.

We may:

- Add new names, methods, or keyword-only parameters with defaults.
- Add new fields to dataclasses with defaults.
- Improve performance, error messages, and internal behavior.

Breaking changes will only ship in major releases (1.0 → 2.0) with a migration note in `CHANGELOG.md`.

### Versions before 1.0

Pre-1.0 versions follow the convention that **minor** bumps may include breaking changes, but every break will be called out in `CHANGELOG.md`. Patch versions are always non-breaking.

### Internal surface

Anything imported from these locations is **not** part of the public API and may change in any release:

- `location_agent._internal.*` — explicit internal package.
- Any submodule attribute not re-exported from `location_agent.__init__`.
- Private attributes (leading underscore) on public classes.
- Module layout: do not import `location_agent.agent`, `location_agent.memory`, etc., directly. Use `from location_agent import ...`.

The `_internal/` package holds work that is not yet stable, such as `FirestoreStore`.

### SessionController carve-out

`SessionController` is exported because the CLI in this repo depends on it, but it is the **interactive loop driver** and is *not* recommended for SDK consumers. Programmatic users should use `Agent`. We reserve the right to change `SessionController`'s constructor signature and method shape across minor versions; treat it as advisory.

## Storage Protocol

`MemoryStorage` is a `typing.Protocol` (runtime-checkable). To plug in an alternate backend (e.g. a hosted store):

```python
from location_agent import Agent, MemoryStorage


class MyStore:
    # implement the methods listed on MemoryStorage
    ...


agent = Agent(store=MyStore())
```

The Protocol's method list is the contract. Adding new methods to `MemoryStorage` in a minor release will only be done with default implementations or runtime fallbacks so existing user-defined stores keep working.

## Plugins

See [plugins.md](plugins.md) for the sensor-adapter plugin contract.
