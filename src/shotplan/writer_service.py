"""Single-writer sidecar for SQLite run history.

The API remains multi-worker for request concurrency, but every finished run
is shipped over loopback to this one process, which owns the only writer.
That removes cross-process SQLite write contention without giving up HTTP
workers. The service is deliberately tiny: it has no planning logic and no
provider credentials.

Run it as a separate systemd unit (see ``deploy/shotplan-writer.service``) or
with ``uvicorn shotplan.writer_service:app --workers 1``.
"""

from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from shotplan.config import get_settings
from shotplan.storage import (
    RunStore,
    StorageError,
    close_all_writers,
    get_writer,
    validate_run_row,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    close_all_writers()


app = FastAPI(
    title="shotplan writer", docs_url=None, redoc_url=None, lifespan=lifespan
)
_STORE: RunStore | None = None


def require_api_key(x_api_key: Annotated[str, Header()] = "") -> None:
    """Reuse ``SHOTPLAN_API_KEY`` when the deployment sets one.

    The sidecar binds loopback, which stops remote callers but not a local
    process: `/save` writes straight into the audit trail, so an unauthenticated
    port let anything on the host fabricate runs. Off by default, exactly like
    the main API, so the offline demo keeps working.
    """
    expected = get_settings().api_key
    if not expected:
        return
    # compare_digest: a byte-by-byte comparison leaks the key prefix by timing.
    if not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


def store() -> RunStore:
    global _STORE
    if _STORE is None:
        _STORE = RunStore(get_settings().db_path)
    return _STORE


class SaveRows(BaseModel):
    rows: list[list[Any]]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/count")
def count() -> dict[str, int]:
    return {"total_runs": store().count()}


@app.post("/save", dependencies=[Depends(require_api_key)])
def save(payload: SaveRows) -> dict[str, int]:
    rows: list[tuple[Any, ...]] = []
    for index, row in enumerate(payload.rows):
        try:
            validate_run_row(tuple(row), index)
        except StorageError as exc:
            # A malformed row is the *client's* error (422), not a storage
            # outage (503). Returning 503 here hid the real cause and let the
            # write-behind logger call it a failed batch.
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        rows.append(tuple(row))
    try:
        writer = get_writer(store())
        for item in rows:
            writer.submit_row(item, wait=True)
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"saved": len(rows)}
