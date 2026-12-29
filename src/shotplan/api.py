"""Optional FastAPI layer.

Import this module only when the `api` extra is installed:
    python -m pip install -e ".[api]"
The core engine has no dependency on this file.
"""

from __future__ import annotations

import datetime as dt
import hmac
import json
import logging
import os
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

try:
    from fastapi import Depends, FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
    from starlette.concurrency import run_in_threadpool
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "FastAPI is an optional dependency. Install with: "
        "python -m pip install -e '.[api]'"
    ) from exc

from . import __version__
from .agents import MockProvider, build_provider
from .booking import booking_headroom
from .brief import understand
from .compare import compare_strategies
from .config import Settings, configure_logging, get_settings
from .domain.constraints import RULES
from .domain.errors import (
    ConfigError,
    DeadlineExceeded,
    KnowledgeError,
    ParseError,
    ProviderError,
    ShotplanError,
    StorageError,
)
from .domain.feasibility import check_feasibility
from .domain.models import PlanRequest
from .faults import fault_tolerance
from .followup_policy import apply_policy
from .ir.constraints import ConstraintGraph
from .ir.travel_conflicts import find_travel_conflicts
from .knowledge.loader import knowledge_version
from .knowledge.tools import get_tools
from .negotiation import headroom, negotiate, styling_upgrades, tradeoffs
from .pipeline import run_plan
from .recovery import recovery_headroom
from .remote import RemoteRunSink
from .robustness import fragility as plan_fragility
from .simulation import simulate
from .storage import (
    RunSink,
    RunStore,
    WaitingRunWriter,
    close_all_writers,
    get_writer,
)


def _heartbeat(stop: threading.Event) -> None:
    """Log gaps in this process's own wall clock.

    A blocked request alone cannot distinguish "waiting on a lock" from "the
    whole process was descheduled". This thread records the gap after it
    resumes, together with process CPU time: a 30s gap with ~0 CPU growth is a
    suspension, not a spin.
    """
    last = time.monotonic()
    while not stop.wait(0.5):
        now = time.monotonic()
        gap_ms = (now - last) * 1000
        last = now
        if gap_ms < 2000:
            continue
        try:
            with open(f"{_HEARTBEAT_LOG}.{os.getpid()}", "a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "gap_ms": round(gap_ms, 1),
                            "cpu_s": round(time.process_time(), 3),
                            "threads": threading.active_count(),
                            "pid": os.getpid(),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        except OSError:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Resolve configuration once and drain the write-behind queue on shutdown.

    Reading the environment on every request made "which config produced this
    run?" unanswerable and re-parsed `.env` thousands of times. Settings are
    now pinned at startup; `app.dependency_overrides[app_settings]` still lets
    tests substitute a specific instance.

    Draining matters too: without it SIGTERM would stop the process with rows
    still queued, which is exactly the failure mode that makes people distrust
    background writes.
    """
    settings = get_settings()
    app.state.settings = settings
    configure_logging(settings)
    if settings.retention_days > 0:
        # Optional housekeeping. A failure here must not stop the service: the
        # database being briefly locked is not a reason to refuse every request.
        try:
            removed = _store(settings).prune_older_than(settings.retention_days)
            if removed:
                _ACCESS_LOG.info(
                    "retention removed %s runs older than %s days",
                    removed, settings.retention_days,
                )
        except StorageError as exc:
            _ACCESS_LOG.warning("retention failed: %s", exc)
    heartbeat_stop = threading.Event()
    heartbeat: threading.Thread | None = None
    if _HEARTBEAT_LOG:
        heartbeat = threading.Thread(
            target=_heartbeat, args=(heartbeat_stop,), name="shotplan-heartbeat", daemon=True
        )
        heartbeat.start()
    try:
        yield
    finally:
        heartbeat_stop.set()
        if heartbeat is not None:
            heartbeat.join(timeout=1.0)
        app.state.settings = None
        close_all_writers(timeout=10.0)


app = FastAPI(
    title="shotplan",
    version=__version__,
    description="可评测、带硬约束校验的旅拍方案 Agent",
    lifespan=lifespan,
)
WEB_DIR = Path(__file__).resolve().parent / "web"
_ACCESS_LOG = logging.getLogger("shotplan.api")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_SLOW_LOG = os.environ.get("SHOTPLAN_SLOW_LOG", "")
_HEARTBEAT_LOG = os.environ.get("SHOTPLAN_HEARTBEAT_LOG", "")

# No CORS middleware on purpose. The bundled UI is served from this same
# origin, so a cross-origin policy would only widen the attack surface: a
# wildcard would let any page call a key-less local deployment. A separate
# frontend needs an explicit allow-list here, not `allow_origins=["*"]`.

# Not every ShotplanError is a client mistake. Keeping the mapping here makes
# a storage outage or an upstream provider failure observable in monitoring
# instead of masquerading as "you sent a bad brief" (422).
_HTTP_STATUS: tuple[tuple[type[ShotplanError], int], ...] = (
    (DeadlineExceeded, 504),
    (ProviderError, 502),
    (StorageError, 503),
    (ConfigError, 500),
    (KnowledgeError, 500),
    (ParseError, 422),
)


def _status_for(exc: ShotplanError) -> int:
    for error_type, status in _HTTP_STATUS:
        if isinstance(exc, error_type):
            return status
    return 500


def _cached_settings(request: Request) -> Settings:
    cached = getattr(request.app.state, "settings", None)
    return cached if isinstance(cached, Settings) else get_settings()


def app_settings(request: Request) -> Settings:
    """FastAPI dependency: the startup snapshot, or env when there is none.

    The fallback keeps direct calls and tests working without a lifespan.
    """
    return _cached_settings(request)


def _store(cfg: Settings) -> RunStore:
    return RunStore(cfg.db_path)


# Annotated keeps the dependency out of argument defaults (ruff B008) and is
# the current FastAPI idiom.
SettingsDep = Annotated[Settings, Depends(app_settings)]


async def enforce_body_limit(request: Request, cfg: SettingsDep) -> None:
    """Cap request bodies on the JSON endpoints that skip /api/plan's parser.

    /api/plan reads the raw body and checks it before json.loads; the newer
    endpoints let FastAPI parse the body first. Without this dependency the
    public deployment promise "request size is capped" would only hold on one
    endpoint. `request.body()` caches, so the later model parsing still works.

    The real cap is `_BodyLimitMiddleware`: by the time a dependency runs, the
    body has already been buffered, so `await request.body()` above merely
    restates a decision the middleware already made. This stays as a cheap
    second line of defence for direct calls that bypass the middleware.
    """
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > cfg.max_body_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"request body exceeds {cfg.max_body_bytes} bytes",
        )
    if len(getattr(request, "_body", b"") or b"") > cfg.max_body_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"request body exceeds {cfg.max_body_bytes} bytes",
        )
    body = await request.body()
    if len(body) > cfg.max_body_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"request body exceeds {cfg.max_body_bytes} bytes",
        )


def require_api_key(request: Request, cfg: SettingsDep) -> None:
    """Optional bearer check: off by default, on as soon as a key is configured."""
    if cfg.api_key and not hmac.compare_digest(
        request.headers.get("x-api-key", ""), cfg.api_key
    ):
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, list[float]] = {}
# Endpoints whose cost is measured in model calls, and how many slots each costs.
# `/api/followup` belongs here: its policy can be `hybrid`/`model`/`shadow`, and
# the last two call the provider. It stayed off the list while it was also off
# the auth list, so a caller could buy model turns for free.
_COSTLY_PATHS: dict[str, int] = {
    "/api/plan": 1,
    "/api/compare": 3,
    "/api/followup": 1,
}
_RATE_BUCKET_SOFT_CAP = 4096


def _purge_idle_rate_buckets(now: float) -> None:
    """Bound memory: a per-client bucket would otherwise live forever.

    Only runs once the map grows past the soft cap, because the common case
    (one client, a handful of buckets) should not pay for a scan.
    """
    if len(_RATE_BUCKETS) < _RATE_BUCKET_SOFT_CAP:
        return
    for client, stamps in list(_RATE_BUCKETS.items()):
        if not stamps or now - stamps[-1] >= 60:
            _RATE_BUCKETS.pop(client, None)


@app.middleware("http")
async def body_limit(request: Request, call_next):
    """Refuse an oversize body *before* it is read into memory.

    `enforce_body_limit` runs as a dependency, i.e. after Starlette has already
    buffered the request body to build the endpoint's `dict` argument. It
    therefore only reported the problem after paying for it: a client could still
    make the process hold an arbitrarily large body, and an oversize body that
    was also invalid JSON surfaced as 422 (parse error) instead of 413.

    Here the length is enforced on the ASGI `receive` side, so the body is never
    accumulated past the cap, with or without a Content-Length header.
    """
    cfg = _cached_settings(request)
    limit = cfg.max_body_bytes
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return JSONResponse(
            status_code=413,
            content={"detail": f"request body exceeds {limit} bytes",
                     "request_id": getattr(request.state, "request_id", None)},
        )
    if request.method in ("POST", "PUT", "PATCH") and limit > 0:
        received = 0
        chunks: list[bytes] = []
        too_large = False
        while True:
            message = await request.receive()
            if message["type"] == "http.disconnect":
                break
            chunk = message.get("body", b"")
            received += len(chunk)
            if received > limit:
                too_large = True
                break
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        if too_large:
            return JSONResponse(
                status_code=413,
                content={"detail": f"request body exceeds {limit} bytes",
                         "request_id": getattr(request.state, "request_id", None)},
            )
        # Replace receive so the endpoint still sees a normal, fully buffered body.
        body = b"".join(chunks)

        async def replay() -> dict[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}

        request._receive = replay
    return await call_next(request)


def _trusted_peer(host: str, cfg: Settings) -> bool:
    """True only for a peer explicitly configured as a reverse proxy."""
    entries = {item.strip() for item in cfg.trusted_proxies.split(",") if item.strip()}
    if not entries:
        return False
    return host in entries or any(
        entry.endswith("*") and host.startswith(entry[:-1]) for entry in entries
    )


def _client_key(request: Request, cfg: Settings) -> str:
    """Rate-limit bucket for this caller.

    `request.client.host` is the socket peer. Behind nginx that is always the
    proxy, so every visitor shared one bucket and one noisy client locked out the
    whole site. `X-Forwarded-For` fixes that, but only when the peer is a proxy we
    configured: otherwise the header is client-controlled and would let a caller
    mint a fresh bucket per request, which is worse than the original bug.
    """
    peer = request.client.host if request.client else "unknown"
    if not _trusted_peer(peer, cfg):
        return peer
    forwarded = request.headers.get("x-forwarded-for", "")
    if not forwarded:
        return peer
    # Left-most entry is the original client; the rest are proxies it passed.
    candidate = forwarded.split(",")[0].strip()
    return candidate or peer


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    """Best-effort per-process limit for the endpoints that cost model calls.

    It is deliberately in-memory: the project has no Redis and a multi-worker
    deployment would need a shared store. It still stops a single client from
    hammering one process, which is the failure mode of a public demo.

    `/api/compare` runs the pipeline three times, so it consumes three slots --
    charging it one slot would let a caller buy 3x the work for the same budget.
    """
    rate_started = time.perf_counter()
    cfg = _cached_settings(request)
    cost = _COSTLY_PATHS.get(request.url.path)
    if cfg.rate_limit_per_minute > 0 and cost:
        client = _client_key(request, cfg)
        now = time.monotonic()
        with _RATE_LOCK:
            _purge_idle_rate_buckets(now)
            bucket = [stamp for stamp in _RATE_BUCKETS.get(client, []) if now - stamp < 60]
            if len(bucket) + cost > cfg.rate_limit_per_minute:
                _RATE_BUCKETS[client] = bucket
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "rate limit exceeded",
                        "request_id": getattr(request.state, "request_id", None),
                    },
                )
            bucket.extend([now] * cost)
            _RATE_BUCKETS[client] = bucket
    response = await call_next(request)
    response.headers["X-RateLimit-Ms"] = (
        f"{(time.perf_counter() - rate_started) * 1000:.1f}"
    )
    return response


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Give every request an id and one machine-parseable access log line.

    The id is echoed in `X-Request-ID` and can be supplied by a proxy, which
    makes a user report ("it failed at 14:02") traceable to one log line.
    Accepted ids are restricted to a safe alphabet so a client cannot forge
    log lines or inject response headers.
    """
    supplied = request.headers.get("x-request-id", "")
    request_id = supplied if _REQUEST_ID.fullmatch(supplied) else uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    started = time.perf_counter()
    request.state.started = started
    try:
        response = await call_next(request)
    except Exception as exc:
        # Never log the exception text: upstream errors sometimes embed the
        # provider key, and this is the one log line emitted for every request.
        # The domain handler above logs the safe subset for ShotplanError; the
        # rest get a type-only line so a stack trace never carries a secret.
        _ACCESS_LOG.error(
            "request_id=%s method=%s path=%s status=unhandled error_type=%s",
            request_id, request.method, request.url.path, type(exc).__name__,
        )
        raise
    elapsed_ms = (time.perf_counter() - started) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Server-Duration-Ms"] = f"{elapsed_ms:.1f}"
    if _SLOW_LOG and elapsed_ms >= 1000:
        # Diagnostics only: distinguishes "slow inside the app/threadpool" from
        # "slow before the ASGI app saw it" (accept queue, socket scheduling).
        try:
            with open(f"{_SLOW_LOG}.{os.getpid()}", "a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "request_id": request_id,
                            "path": request.url.path,
                            "status": response.status_code,
                            "duration_ms": round(elapsed_ms, 1),
                            "pipeline_ms": response.headers.get(
                                "X-Pipeline-Duration-Ms", ""
                            ),
                            "persist_ms": response.headers.get(
                                "X-Persist-Duration-Ms", ""
                            ),
                            "queue_ms": response.headers.get(
                                "X-Queue-Duration-Ms", ""
                            ),
                            "sink_setup_ms": response.headers.get(
                                "X-Sink-Setup-Ms", ""
                            ),
                            "post_ms": response.headers.get(
                                "X-Post-Duration-Ms", ""
                            ),
                            "body_ms": response.headers.get(
                                "X-Body-Duration-Ms", ""
                            ),
                            "pre_endpoint_ms": response.headers.get(
                                "X-Pre-Endpoint-Ms", ""
                            ),
                            "rate_limit_ms": response.headers.get(
                                "X-RateLimit-Ms", ""
                            ),
                            "pid": os.getpid(),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        except OSError:
            pass
    _ACCESS_LOG.info(
        "request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
        request_id, request.method, request.url.path,
        response.status_code, elapsed_ms,
    )
    return response


class _TimedSink:
    """Measure the persistence leg separately from the planning pipeline."""

    def __init__(self, sink: RunSink) -> None:
        self.sink = sink
        self.last_ms = 0.0

    def save(self, result) -> str:
        started = time.perf_counter()
        try:
            return self.sink.save(result)
        finally:
            self.last_ms = (time.perf_counter() - started) * 1000


@lru_cache(maxsize=4)
def _remote_sink(url: str, api_key: str = "") -> RemoteRunSink:
    # The key is part of the cache key: two settings objects with different keys
    # must not share a client that always sends the first one.
    return RemoteRunSink(url, api_key=api_key)


def _sink(cfg: Settings) -> RunSink | None:
    """Where a finished run goes: nowhere, disk now, the queue, or one writer."""
    if cfg.writer_url:
        return _remote_sink(cfg.writer_url, cfg.api_key)
    if cfg.persist_mode == "off":
        return None
    store = _store(cfg)
    if cfg.persist_mode == "async":
        return get_writer(store)
    if cfg.persist_mode == "batch":
        return WaitingRunWriter(get_writer(store))
    return store


@app.get("/api/health")
def health(cfg: SettingsDep) -> dict[str, Any]:
    return {"status": "ok", "provider": cfg.provider, "version": __version__}


@app.get("/api/config", dependencies=[Depends(require_api_key)])
def config(cfg: SettingsDep) -> dict[str, Any]:
    payload = cfg.masked()
    if cfg.writer_url:
        payload["writer"] = {"mode": "remote", "url": cfg.writer_url}
    elif cfg.persist_mode in ("async", "batch"):
        # Make the queue observable: pending rows are the honest answer to
        # "did my write land?", and sync_fallbacks means it is saturated.
        payload["writer"] = get_writer(_store(cfg)).stats.to_dict()
    return payload


@app.exception_handler(StorageError)
async def storage_error_handler(request: Request, exc: StorageError) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "detail": str(exc),
            "request_id": getattr(request.state, "request_id", None),
        },
    )


@app.exception_handler(ShotplanError)
async def shotplan_error_handler(request: Request, exc: ShotplanError) -> JSONResponse:
    """Map every domain failure to a stable status instead of a bare 500.

    `/api/plan` has its own try/except, but `/api/compare`, `/api/followup` and
    the other endpoints do not. Without a shared handler an upstream
    ProviderError becomes a generic 500, and the generic 500 from
    `request_context` logs the full exception text (which may carry a key).
    Log only the type here; the client gets a short, non-sensitive detail.
    """
    status = _status_for(exc)
    _ACCESS_LOG.warning(
        "request_id=%s domain_error=%s status=%s",
        getattr(request.state, "request_id", None),
        type(exc).__name__,
        status,
    )
    detail = str(exc) if status < 500 else "internal server error"
    return JSONResponse(
        status_code=status,
        content={
            "detail": detail,
            "request_id": getattr(request.state, "request_id", None),
        },
    )


@app.post(
    "/api/compare",
    dependencies=[Depends(require_api_key), Depends(enforce_body_limit)],
)
def compare_plans(payload: dict[str, Any], cfg: SettingsDep) -> dict[str, Any]:
    """Three real plans, three explicit trade-offs, one evidenced recommendation.

    Runs the pipeline three times, so it must be behind the same auth and rate
    limit as /api/plan -- an unauthenticated triple-run endpoint is a 3x cost
    amplifier for anyone who finds it.
    """
    raw = payload.get("request")
    if not isinstance(raw, dict):
        raise HTTPException(status_code=422, detail="request must be an object")
    request = PlanRequest.from_dict(raw)
    result = compare_strategies(request, settings=cfg, provider=build_provider(cfg))
    # Cost is invisible otherwise: compare writes no runs, so /api/summary never
    # sees these three generations unless they are reported here.
    result["cost_cny"] = round(
        sum(float(s["metrics"].get("cost_cny", 0.0)) for s in result["strategies"]), 6
    )
    result["runs_executed"] = len(result["strategies"])
    return result


@app.post(
    "/api/understand",
    dependencies=[Depends(require_api_key), Depends(enforce_body_limit)],
)
def understand_brief(payload: dict[str, Any]) -> dict[str, Any]:
    """One free-form sentence -> structured request + visible assumptions.

    This is the entry point that makes the product feel less like a form and
    more like a conversation. Everything inferred is returned with its source
    and evidence, so the user can correct it before generating anything.
    """
    text = payload.get("text") or ""
    if not isinstance(text, str) or not text.strip():
        raise HTTPException(status_code=422, detail="text must be a non-empty string")
    today_raw = payload.get("today")
    today = None
    if today_raw:
        try:
            today = dt.date.fromisoformat(str(today_raw))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="today must be YYYY-MM-DD") from exc
    try:
        parsed = understand(text[:500], today=today, tools=get_tools())
    except ValueError as exc:
        # Defensive boundary: a date the brief parser could not recover from
        # is a client error, never a 500.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result = parsed.to_dict()
    verdict = check_feasibility(parsed.request, get_tools())
    result["feasibility"] = verdict.to_dict()
    result["negotiations"] = (
        [option.to_dict() for option in negotiate(parsed.request, tools=get_tools())]
        if not verdict.feasible else []
    )
    result["headroom"] = (
        [option.to_dict() for option in headroom(parsed.request, tools=get_tools())]
        if verdict.feasible else []
    )
    result["tradeoffs"] = (
        [option.to_dict() for option in tradeoffs(parsed.request, tools=get_tools())]
        if verdict.feasible else []
    )
    result["styling_options"] = (
        [option.to_dict() for option in styling_upgrades(parsed.request, tools=get_tools())]
        if verdict.feasible else []
    )
    return result


def _followup_provider(settings: Settings):
    """A provider only when a policy could use one.

    ``rules`` must stay free, and a mock provider has no proposals to compile,
    so both cases skip construction entirely.
    """
    if settings.followup_policy == "rules" or settings.provider == "mock":
        return None
    try:
        return build_provider(settings)
    except Exception:  # a broken provider must not break the fast path
        return None


@app.post(
    "/api/followup",
    dependencies=[Depends(require_api_key), Depends(enforce_body_limit)],
)
def followup_brief(payload: dict[str, Any], settings: SettingsDep) -> dict[str, Any]:
    """Adjust the previous brief and say which fields changed.

    The parser is chosen by ``SHOTPLAN_FOLLOWUP_POLICY`` (rules | hybrid |
    model | shadow). It defaults to ``rules``: sub-second and free. ``shadow``
    answers with rules but also calls the model and logs the disagreement, which
    is how real-traffic evidence gets collected without changing behaviour.
    """
    text = payload.get("text") or ""
    if not isinstance(text, str) or not text.strip():
        raise HTTPException(status_code=422, detail="text must be a non-empty string")
    previous = payload.get("previous")
    if not isinstance(previous, dict):
        raise HTTPException(status_code=422, detail="previous must be a request object")
    request = PlanRequest.from_dict(previous)
    graph_raw = payload.get("graph")
    if graph_raw is not None:
        if not isinstance(graph_raw, dict):
            raise HTTPException(status_code=422, detail="graph must be an object")
        try:
            graph = ConstraintGraph.from_dict(graph_raw)
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"invalid graph: {exc}") from exc
        outcome = apply_policy(
            request,
            text[:500],
            policy=settings.followup_policy,
            provider=_followup_provider(settings),
            graph=graph,
            shadow_path=settings.followup_shadow_path or None,
        )
    else:
        outcome = apply_policy(
            request,
            text[:500],
            policy=settings.followup_policy,
            provider=_followup_provider(settings),
            shadow_path=settings.followup_shadow_path or None,
        )
    result = outcome.result
    body = result.followup.to_dict()
    body["graph"] = result.graph.to_dict()
    body["patches"] = [patch.to_dict() for patch in result.patches]
    conflicts = {item.code: item for item in result.conflicts}
    for item in find_travel_conflicts(result.graph):
        conflicts[item.code] = item
    body["conflicts"] = [item.to_dict() for item in conflicts.values()]
    body["policy"] = outcome.policy
    body["used_model"] = outcome.used_model
    if outcome.notes:
        body["policy_notes"] = outcome.notes
    if outcome.shadow is not None:
        body["shadow_diff"] = outcome.shadow["diff"]
    return body


@app.get("/api/catalog")
def catalog() -> dict[str, Any]:
    """What the knowledge base can actually plan for.

    The web client used to hardcode one city and five styles, so adding a city
    to the data never made it reachable in the product. Both dropdowns are now
    generated from here; a new city becomes usable without a frontend change.
    """
    tools = get_tools()
    cities = []
    for city_id in tools.city_ids():
        city = tools.city(city_id)
        locations = tools.locations(city_id)
        cities.append({
            "id": city_id,
            "name": city["name"],
            "center": city["center"],
            "location_count": len(locations),
            "indoor_count": sum(1 for loc in locations if loc["indoor"]),
            "tags": sorted({tag for loc in locations for tag in loc["tags"]}),
            "source_freshness": min(
                (loc.get("last_verified_at") or "") for loc in locations
            ),
        })
    styles = [
        {
            "id": s["id"],
            "name": s["name"],
            "era": s["era"],
            "price_cny": s["price_cny"],
            "suitable_tags": s["suitable_tags"],
        }
        for s in tools.styles()
    ]
    return {
        "cities": cities,
        "styles": styles,
        "city_count": len(cities),
        "style_count": len(styles),
        "location_count": sum(c["location_count"] for c in cities),
        "knowledge_version": knowledge_version(),
    }


@app.get("/api/rules")
def rules() -> dict[str, Any]:
    return {"count": len(RULES), "rules": RULES}


@app.post("/api/plan", dependencies=[Depends(require_api_key)])
async def create_plan(request: Request, cfg: SettingsDep) -> JSONResponse:
    endpoint_started = time.perf_counter()
    pre_endpoint_ms = (
        endpoint_started - getattr(request.state, "started", endpoint_started)
    ) * 1000
    try:
        raw = await request.body()
        body_ms = (time.perf_counter() - endpoint_started) * 1000
        if len(raw) > cfg.max_body_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"request body exceeds {cfg.max_body_bytes} bytes",
            )
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            raise ValueError(f"body must be valid JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        brief = PlanRequest.from_dict(body)
        # `mock_mode` is a demo aid. With a real provider configured, a client
        # must not be able to swap it for the offline planner.
        mode = body.pop("mock_mode", None) if cfg.provider == "mock" else None
        provider = (
            MockProvider(mode=mode)
            if mode in ("good", "naive")
            else build_provider(cfg)
        )
        sink_started = time.perf_counter()
        sink = _sink(cfg)
        timed_sink = _TimedSink(sink) if sink is not None else None
        sink_setup_ms = (time.perf_counter() - sink_started) * 1000
        # The pipeline is synchronous CPU work (and, with a real provider, blocking
        # network I/O). Calling it directly from an async endpoint would block the
        # event loop and serialise every request. Hand it to the threadpool.
        thread_started = 0.0

        def _work():
            nonlocal thread_started
            thread_started = time.perf_counter()
            return run_plan(
                brief,
                provider=provider,
                store=timed_sink,
                settings=cfg,
                max_repairs=cfg.max_repairs,
                request_id=request.state.request_id,
            )

        result = await run_in_threadpool(_work)
        # Attached at the boundary, not inside `to_dict()`: the radius costs ~16
        # extra validations, and putting it in the stored payload would make the
        # pipeline benchmark measure this module instead of the pipeline.
        fragility_payload = None
        faults_payload = None
        recovery_payload = None
        booking_payload = None
        simulation_payload = None
        if result.status == "ok" and result.plan.slots:
            fragility_payload = plan_fragility(result.plan, result.request).to_dict()
            # 0.3ms: cheap enough to answer "and what if the venue is closed?"
            # in the same response as "how much delay does it absorb?".
            faults_payload = fault_tolerance(result.plan, result.request).to_dict()
            # ~13ms: the most human-readable number of the three ("a 20-minute
            # overrun is survivable if you cut 20 minutes of shooting").
            recovery_payload = recovery_headroom(result.plan, result.request).to_dict()
            booking_payload = booking_headroom(result.plan, result.request).to_dict()
            # ~10ms for 100 trials: the only number on the page a client reads
            # without being taught what a radius is.
            simulation_payload = simulate(result.plan, result.request, trials=100).to_dict()
        queue_ms = (thread_started - endpoint_started) * 1000
        pipeline_ms = result.trace.wall_duration_ms or result.trace.total_duration_ms
        persist_ms = timed_sink.last_ms if timed_sink is not None else 0.0
        post_started = time.perf_counter()
        body = result.to_dict()
        if fragility_payload is not None:
            body["fragility"] = fragility_payload
        if faults_payload is not None:
            body["faults"] = faults_payload
        if recovery_payload is not None:
            body["recovery"] = recovery_payload
        if booking_payload is not None:
            body["booking"] = booking_payload
        if simulation_payload is not None:
            body["simulation"] = simulation_payload
        response = JSONResponse(
            body,
            headers={
                "X-Pipeline-Duration-Ms": f"{pipeline_ms:.1f}",
                "X-Persist-Duration-Ms": f"{persist_ms:.1f}",
                "X-Queue-Duration-Ms": f"{queue_ms:.1f}",
                "X-Sink-Setup-Ms": f"{sink_setup_ms:.1f}",
                "X-Body-Duration-Ms": f"{body_ms:.1f}",
                "X-Pre-Endpoint-Ms": f"{pre_endpoint_ms:.1f}",
            },
        )
        response.headers["X-Post-Duration-Ms"] = (
            f"{(time.perf_counter() - post_started) * 1000:.1f}"
        )
        return response
    except ShotplanError as exc:
        raise HTTPException(status_code=_status_for(exc), detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/runs", dependencies=[Depends(require_api_key)])
def runs(cfg: SettingsDep, limit: int = 20) -> list[dict[str, Any]]:
    return _store(cfg).recent(min(max(limit, 1), 100))


@app.get("/api/runs/{run_id}", dependencies=[Depends(require_api_key)])
def run_detail(run_id: str, cfg: SettingsDep) -> dict[str, Any]:
    found = _store(cfg).get(run_id)
    if found is None:
        raise HTTPException(status_code=404, detail="run not found")
    return found


def _export_payload(run_id: str, cfg: Settings) -> dict[str, Any]:
    payload = _store(cfg).get(run_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="run not found")
    return payload


@app.get("/api/runs/{run_id}/export.md", dependencies=[Depends(require_api_key)])
def export_markdown(run_id: str, cfg: SettingsDep) -> Response:
    from .export import plan_to_markdown, safe_filename

    text = plan_to_markdown(_export_payload(run_id, cfg))
    filename = f"shotplan-{safe_filename(run_id)}.md"
    return Response(
        text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/runs/{run_id}/export.ics", dependencies=[Depends(require_api_key)])
def export_ics(run_id: str, cfg: SettingsDep) -> Response:
    from .export import plan_to_ics, safe_filename

    try:
        text = plan_to_ics(_export_payload(run_id, cfg))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    filename = f"shotplan-{safe_filename(run_id)}.ics"
    return Response(
        text,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/summary", dependencies=[Depends(require_api_key)])
def summary(cfg: SettingsDep) -> dict[str, Any]:
    return _store(cfg).summary()


@app.get("/api/stats", dependencies=[Depends(require_api_key)])
def stats(cfg: SettingsDep, limit: int = 200) -> dict[str, Any]:
    from .observability import build_dashboard

    return build_dashboard(_store(cfg), min(max(limit, 1), 1000))


@app.get("/metrics", dependencies=[Depends(require_api_key)], response_class=PlainTextResponse)
def metrics(cfg: SettingsDep, limit: int = 200):
    """Prometheus scrape endpoint. Same data as /api/stats, in text format."""
    from .observability import build_dashboard, render_prometheus

    dashboard = build_dashboard(_store(cfg), min(max(limit, 1), 1000))
    return PlainTextResponse(
        render_prometheus(dashboard),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@app.get("/")
def index() -> FileResponse:
    page = WEB_DIR / "index.html"
    if not page.exists():
        raise HTTPException(status_code=404, detail="web/index.html missing")
    return FileResponse(page)


@app.get("/{asset_name}")
def asset(asset_name: str) -> FileResponse:
    allowed = {"app.js", "styles.css"}
    if asset_name not in allowed:
        raise HTTPException(status_code=404, detail="not found")
    target = WEB_DIR / asset_name
    if not target.exists():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(target)


class _PureTimingMiddleware:
    """Minimal ASGI middleware used only to test BaseHTTPMiddleware overhead.

    It sets the same request id/start state the endpoint needs and adds the
    timing headers, but has no response-body wrapper. Enable with
    ``SHOTPLAN_PURE_MIDDLEWARE=1``.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        supplied = request.headers.get("x-request-id", "")
        request_id = (
            supplied if _REQUEST_ID.fullmatch(supplied) else uuid.uuid4().hex[:16]
        )
        scope.setdefault("state", {})["request_id"] = request_id
        scope["state"]["started"] = time.perf_counter()

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, _send)


if os.environ.get("SHOTPLAN_PURE_MIDDLEWARE") == "1":
    app.user_middleware.clear()
    app.add_middleware(_PureTimingMiddleware)
