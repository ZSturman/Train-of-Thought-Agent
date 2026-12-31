"""Write ``docs/openapi.json`` from the web service. Requires the ``api`` extra."""

import json
from pathlib import Path

from location_agent.api import app

target = Path(__file__).resolve().parents[1] / "docs" / "openapi.json"
target.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
print(f"Wrote {target}")
