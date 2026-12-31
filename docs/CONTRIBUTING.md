# Contributing

Bug reports, questions and small fixes are welcome. For a larger change, [open an issue](https://github.com/ZSturman/Train-of-Thought-Agent/issues) first so we can agree on the direction.

## Local workflow

```bash
python3 -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pre-commit install
```

Before opening a pull request:

```bash
ruff check .
ruff format --check .
mypy
pytest --cov=location_agent
```

If you changed the visual version, also run it in real browsers:

```bash
pip install -e ".[dev,browser]"
playwright install chromium firefox webkit
pytest tests/browser
```

If you changed the web service, update its description with `python scripts/write_openapi.py`. Commands and outputs in the README and the examples guide are checked by tests, so change them together with the code.

## Documentation Expectations

This project is phase-driven. Code changes often need a matching update in one or more of these files:

| File | Update when |
| --- | --- |
| `CURRENT_PHASE.md` | The active phase behavior, commands, schema, or validation checklist changes. |
| `VALIDATION.md` | A phase is accepted, retested, or known validation state changes. |
| `CHANGELOG.md` | A meaningful implementation change lands. |
| `DECISIONS.md` | A design choice creates a constraint future contributors should understand. |
| `PROJECT_ROADMAP.md` | The phase plan changes. |
| `MEDIA_PLAN.md` | Media requirements or scenario ladder changes. |
| `media/catalog.json` | A committed media asset is added, removed, or repurposed. |

## Media Fixture Rules

Committed media should stay small, deterministic, and registered.

- Put fixture files under `media/core_images/` unless a later phase defines a new media pack.
- Add every committed asset to `media/catalog.json`.
- Add or update a scenario file in `media/scenarios/` when a phase depends on that asset.
- Record source kind and license for every media asset.
- Keep optional screenshots, GIFs, and videos under `docs/assets/` when they are for documentation rather than tests.

## Code Style Notes

- Prefer the existing standard-library style.
- Keep changes close to the phase goal.
- Preserve schema migrations for older runtime files.
- Do not store assistant-generated claims as persisted truth.
- Keep tests focused on behavior, migration, persistence, and validation invariants.

## Pull requests

Say what changed, why, how you tested it, and what limitations remain.

## Releasing

1. Update `__version__` in `src/location_agent/__init__.py` and `CHANGELOG.md`, and merge to `main` with every check green.
2. Tag the merge commit `vX.Y.Z` and push the tag. GitHub Actions publishes it to PyPI.
3. Create the GitHub release from the tag, and install the published version in a clean environment to check it.

The public demo is rebuilt from `main` automatically.
