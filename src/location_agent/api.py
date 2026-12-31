"""HTTP API for the location-agent SDK. Requires ``pip install 'tot-agent[api]'``.

Run with::

    uvicorn location_agent.api:app --host 0.0.0.0 --port 8080

Environment variables
---------------------
TOT_API_KEY
    Required. API key that clients supply via the ``X-API-Key`` request header.
TOT_STORAGE_BACKEND
    ``local`` (default) or ``firestore``.
TOT_RUNTIME_DIR
    Path for local JSON storage. Defaults to ``./runtime``.
TOT_TENANT_ID
    Default Firestore tenant ID. Overridden per-request by ``X-Tenant-ID`` header.
    Defaults to ``default``. Anyone holding the API key can name any tenant, so
    keep the key on a server that decides the tenant itself; never in a browser.
TOT_GCP_PROJECT
    GCP project ID for Firestore (optional; falls back to Application Default
    Credentials).
"""

from __future__ import annotations

import os
import secrets
import threading
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Security, status
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from location_agent import __version__
from location_agent.agent import Agent
from location_agent.logging import EventLogger
from location_agent.memory import LabelConflictError
from location_agent.models import LabelNameError, TenantIdError

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Train-of-Thought Agent",
    version=__version__,
    description=(
        "HTTP API for the Train-of-Thought Location Agent SDK. "
        "All endpoints require an ``X-API-Key`` header."
    ),
    openapi_tags=[
        {"name": "learning", "description": "Teach the agent new locations."},
        {"name": "recognition", "description": "Recognize observed locations."},
        {"name": "inspection", "description": "Inspect and manage learned state."},
    ],
)

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

_API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=True)


def _require_api_key(key: str = Security(_API_KEY_HEADER)) -> str:
    expected = os.environ.get("TOT_API_KEY", "")
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TOT_API_KEY is not configured on this server.",
        )
    # Constant-time comparison prevents timing-based key enumeration.
    if not secrets.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key.",
        )
    return key


# ---------------------------------------------------------------------------
# Agent factory
# ---------------------------------------------------------------------------

_local_agent_singleton: Agent | None = None
_agent_lock: threading.Lock = threading.Lock()

# Cache of per-tenant Firestore agents (tenant_id → Agent)
_firestore_agents: dict[str, Agent] = {}
_firestore_lock: threading.Lock = threading.Lock()


def _make_firestore_agent(tenant_id: str) -> Agent:
    from location_agent._internal.firestore_store import (
        FirestoreStore,
    )

    project_id = os.environ.get("TOT_GCP_PROJECT") or None
    store = FirestoreStore(tenant_id=tenant_id, project_id=project_id)
    # No local event log: it would mix every tenant's observations in one file.
    return Agent(store=store, logger=EventLogger(None))


def get_agent(
    x_tenant_id: str | None = Header(default=None),
) -> Agent:
    """Return an Agent scoped to the request tenant.

    - Firestore backend: one Agent per unique ``X-Tenant-ID`` header value.
      Falls back to ``TOT_TENANT_ID`` env var when header is absent.
    - Local backend: single process-wide singleton (tenant header ignored).

    Override via ``app.dependency_overrides[get_agent]`` in tests.
    """
    backend = os.environ.get("TOT_STORAGE_BACKEND", "local")

    if backend == "firestore":
        tenant_id = x_tenant_id or os.environ.get("TOT_TENANT_ID", "default")
        with _firestore_lock:
            if tenant_id not in _firestore_agents:
                try:
                    _firestore_agents[tenant_id] = _make_firestore_agent(tenant_id)
                except TenantIdError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
                    ) from exc
            return _firestore_agents[tenant_id]

    # Local backend — singleton
    global _local_agent_singleton
    with _agent_lock:
        if _local_agent_singleton is None:
            runtime_dir = os.environ.get("TOT_RUNTIME_DIR", "./runtime")
            _local_agent_singleton = Agent(runtime_dir=runtime_dir)
    return _local_agent_singleton


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class LearnScalarRequest(BaseModel):
    value: float = Field(..., ge=0.0, le=1.0, description="Scalar observation in [0.0, 1.0].")
    label: str = Field(..., min_length=1, max_length=256, description="Location label.")


class RecognizeScalarRequest(BaseModel):
    value: float = Field(..., ge=0.0, le=1.0, description="Scalar observation to recognize.")


class ConfirmRequest(BaseModel):
    value: float = Field(..., ge=0.0, le=1.0)
    location_id: str = Field(..., min_length=1, max_length=128)


class CorrectRequest(BaseModel):
    value: float = Field(..., ge=0.0, le=1.0)
    location_id: str = Field(..., min_length=1, max_length=128)
    new_label: str = Field(..., min_length=1, max_length=256)
    same_place: bool = Field(
        False,
        description="False: the guess named the wrong place, so file the value under "
        "new_label. True: right place, wrong name, so rename it.",
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.post("/learn", tags=["learning"], summary="Learn a scalar observation.")
def learn(
    request: LearnScalarRequest,
    agent: Agent = Depends(get_agent),
    _key: str = Security(_require_api_key),
) -> dict[str, Any]:
    try:
        result = agent.learn_scalar(request.value, request.label)
    except LabelNameError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except LabelConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {
        "location_id": result.location_id,
        "label": result.label,
        "created": result.created,
        "snapshot": result.snapshot,
    }


@app.post("/recognize", tags=["recognition"], summary="Recognize a scalar observation.")
def recognize(
    request: RecognizeScalarRequest,
    agent: Agent = Depends(get_agent),
    _key: str = Security(_require_api_key),
) -> dict[str, Any]:
    result = agent.recognize_scalar(request.value)
    return {
        "is_known": result.is_known,
        "label": result.label,
        "confidence": result.confidence,
        "location_id": result.location_id,
        "context": list(result.context),
    }


@app.post("/confirm", tags=["recognition"], summary="Confirm a recognition was correct.")
def confirm(
    request: ConfirmRequest,
    agent: Agent = Depends(get_agent),
    _key: str = Security(_require_api_key),
) -> dict[str, Any]:
    try:
        return agent.confirm_scalar(request.value, request.location_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.post("/correct", tags=["recognition"], summary="Correct a wrong recognition.")
def correct(
    request: CorrectRequest,
    agent: Agent = Depends(get_agent),
    _key: str = Security(_require_api_key),
) -> dict[str, Any]:
    try:
        return agent.correct_scalar(
            request.value,
            request.location_id,
            request.new_label,
            same_place=request.same_place,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (LabelNameError, LabelConflictError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@app.get("/inspect", tags=["inspection"], summary="Inspect the full learned state.")
def inspect(
    agent: Agent = Depends(get_agent),
    _key: str = Security(_require_api_key),
) -> dict[str, Any]:
    return agent.inspect()


@app.post("/reset", tags=["inspection"], summary="Clear all learned location memory.")
def reset(
    agent: Agent = Depends(get_agent),
    _key: str = Security(_require_api_key),
) -> dict[str, Any]:
    cleared = agent.reset()
    return {"cleared": cleared}
