"""SQLite persistence for run history. Standard library only.

Every run is stored with its full request, plan, validation and trace, so a
quality regression can always be traced back to the exact inputs and prompt.

Two write strategies share one schema:

* ``RunStore.save``  - synchronous, committed before the caller returns.
* ``RunWriter.save`` - enqueues and returns; one background thread batches up
  to N rows per transaction. This is the fix for the measured bottleneck in
  docs/worker-bottleneck.md: the write is the largest single cost on the
  request's critical path.

The writer never drops a row. If its queue is saturated it performs a
synchronous write instead, which is slower for that one request but keeps the
"every accepted request is stored" contract that the HTTP gates assert. What it
does trade is durability *at the instant of a hard kill*: rows still in the
queue are gone. That window is measured in tests/test_write_behind.py rather
than denied. See ADR 0012.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import logging
import os
import queue
import re
import sqlite3
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from .domain.errors import StorageError
from .domain.models import PlanResult

logger = logging.getLogger(__name__)

# Storage errors reach HTTP clients through the 503 handler, so anything that
# echoes an exception's own text must not carry the deployment's filesystem
# layout. sqlite3 is platform-dependent here: on POSIX it appends the database
# path to "unable to open database file", on Windows it does not. Scrubbing the
# text rather than only the arguments we pass keeps the guarantee portable.
_ABSOLUTE_PATH = re.compile(r"(?<![\w./\\-])(?:[A-Za-z]:[\\/]|/)[^\s'\"]*")


def _scrub_paths(message: str) -> str:
    """Replace absolute filesystem paths in *message* with ``<path>``."""
    return _ABSOLUTE_PATH.sub("<path>", message)

# Bump together with a migration. `PRAGMA user_version` is the only schema
# marker SQLite stores for us; without it, adding a column silently breaks
# every existing database at runtime.
_SCHEMA_VERSION = 2

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    created_at    TEXT NOT NULL,
    request_id    TEXT NOT NULL,
    provider      TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'ok',
    score         REAL NOT NULL,
    hard_pass     INTEGER NOT NULL,
    repair_count  INTEGER NOT NULL,
    duration_ms   REAL NOT NULL,
    cost_cny      REAL NOT NULL,
    payload       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at DESC);
"""

_INSERT = """
INSERT OR REPLACE INTO runs
    (run_id, created_at, request_id, provider, prompt_version, status,
     score, hard_pass, repair_count, duration_ms, cost_cny, payload)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def validate_run_row(row: tuple[Any, ...], index: int = 0) -> None:
    """Keep malformed rows out of the audit trail.

    SQLite's dynamic typing accepts a string where a REAL was declared, so
    without this check a single poisoned write (e.g. the remote ``/save``
    sidecar receiving ``score="not-a-number"``) makes every later stats or
    metrics read raise. Text fields must be strings, numeric fields finite
    numbers, and the flag/count fields real integers (not bools).

    Raised as ``StorageError`` so callers that write locally translate it to a
    clean HTTP error; the writer service does the same for its remote path.
    """
    from math import isfinite

    if len(row) != 12:
        raise StorageError(f"row {index} has {len(row)} fields, expected 12")
    for pos in (0, 1, 2, 3, 4, 5, 11):
        if not isinstance(row[pos], str):
            raise StorageError(f"row {index} field {pos} must be a string")
    for pos in (6, 9, 10):
        value = row[pos]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise StorageError(f"row {index} field {pos} must be a number")
        if not isfinite(float(value)):
            raise StorageError(f"row {index} field {pos} must be finite")
    for pos in (7, 8):
        value = row[pos]
        if isinstance(value, bool) or not isinstance(value, int):
            raise StorageError(f"row {index} field {pos} must be an integer")


class RunStore:
    # Schema creation is process-global: the API builds a store per request, so a
    # naive `CREATE TABLE` + `PRAGMA journal_mode=WAL` on every instantiation
    # races under concurrency and surfaces as "database is locked" (HTTP 422).
    _INIT_LOCK = threading.Lock()
    # Key -> (st_dev, st_ino) of the file we schematised. A plain set was wrong:
    # deleting the database and creating a new file at the same path kept the
    # cache hit, so the process never created the table and every read failed
    # with "no such table: runs" until restart.
    _INITIALISED: dict[str, tuple[int, int]] = {}
    # One SQLite file = one writer. A single process-wide lock made two
    # unrelated databases serialise on each other; key by resolved path.
    _WRITE_LOCKS: dict[str, threading.Lock] = {}
    _LOCKS_GUARD = threading.Lock()
    _RETRIES = 3

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._init()

    def _write_lock(self) -> threading.Lock:
        key = str(self.path.resolve())
        with self._LOCKS_GUARD:
            return self._WRITE_LOCKS.setdefault(key, threading.Lock())

    def _connect(self) -> sqlite3.Connection:
        # timeout is SQLite's busy timeout: under concurrent writers the default
        # (5s) is fine, but making it explicit documents the intent.
        conn = sqlite3.connect(self.path, timeout=5.0)
        return conn

    @staticmethod
    def _identity(path: Path) -> tuple[int, int] | None:
        """Stable identity of the file behind `path`, or None if it is missing.

        Only the device/inode pair is used: size and mtime change on every
        write, so including them would turn every save into a re-init (the race
        this cache exists to avoid). A replaced database gets a new inode, which
        is exactly the case that used to poison the cache.
        """
        try:
            stat = path.stat()
        except OSError:
            return None
        # An empty file cannot be a schematised database (ours always contains
        # tables). Truncating in place keeps the inode, so this is what catches
        # "the file was emptied" without paying for a query on every request.
        if stat.st_size == 0:
            return None
        inode = getattr(stat, "st_ino", 0)
        device = getattr(stat, "st_dev", 0)
        if not inode:
            # Filesystems that do not report an inode cannot be told apart after
            # a replace, so never trust the cache there.
            return None
        return (device, inode)

    def _init(self) -> None:
        """Create the schema, tolerating a concurrent worker doing it first.

        uvicorn starts N workers at once; on a fresh database they all run
        `PRAGMA journal_mode=WAL` and `executescript`. SQLite can answer one of
        them with "attempt to write a read-only database" while another holds
        the creation lock. That is a transient startup race, not a read-only
        filesystem, so retry briefly instead of failing the first request with
        a 503. The error was observed at 4 workers in `evals/http_load.py`.
        """
        key = str(self.path.resolve())
        with self._INIT_LOCK:
            identity = self._identity(self.path)
            # The cache must key on the file, not the path string: replacing (or
            # emptying) the database would otherwise leave the process convinced
            # the schema exists, and every read failed with "no such table: runs"
            # until restart.
            if identity is not None and self._INITIALISED.get(key) == identity:
                return
            self._INITIALISED.pop(key, None)
            last: Exception | None = None
            for attempt in range(self._RETRIES):
                try:
                    self._init_once()
                    fresh = self._identity(self.path)
                    if fresh is not None:
                        self._INITIALISED[key] = fresh
                    return
                except sqlite3.OperationalError as exc:
                    last = exc
                    message = str(exc).lower()
                    retryable = any(
                        token in message
                        for token in ("locked", "readonly", "read-only", "busy")
                    )
                    if not retryable:
                        break
                    time.sleep(0.05 * (attempt + 1))
                except (OSError, sqlite3.Error) as exc:
                    last = exc
                    break
            # No absolute path in the message: this string is returned verbatim
            # to HTTP clients through the 503 handler, and it leaked the
            # deployment's filesystem layout. The exception's own text carries
            # the path on POSIX, so scrubbing our argument alone is not enough.
            raise StorageError(
                f"cannot initialise the run database: {_scrub_paths(str(last))}"
            ) from last

    def _init_once(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(self._connect()) as conn:
            # WAL lets readers proceed during a write and removes the
            # rollback-journal fsync from the commit path. Measured by
            # evals/loadtest.py: at 4 concurrent writers p95 fell from
            # ~209ms to ~55ms and throughput roughly doubled. See
            # docs/loadtest.md for the full table.
            conn.execute("PRAGMA journal_mode=WAL")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version > _SCHEMA_VERSION:
                raise StorageError(
                    f"database {self.path} was written by a newer schema "
                    f"(v{version} > v{_SCHEMA_VERSION}); upgrade shotplan"
                )
            conn.executescript(_SCHEMA)
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()
            }
            if "status" not in columns:
                # v1 databases predate the status column. The whole payload is
                # already stored, so the backfill is exact.
                conn.execute(
                    "ALTER TABLE runs ADD COLUMN status TEXT NOT NULL DEFAULT 'ok'"
                )
            if version < _SCHEMA_VERSION:
                conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            # closing() does not commit; the migration must survive.
            conn.commit()

    def save(self, result: PlanResult) -> str:
        self.save_many([result])
        return result.trace.run_id

    def save_many(self, results: Sequence[PlanResult]) -> int:
        """Insert several runs in one transaction.

        Batching is what makes write-behind worthwhile: SQLite commits per
        transaction, so 32 rows cost one fsync instead of 32. The rows are
        written with INSERT OR REPLACE, so a retry after a lock timeout cannot
        duplicate a run.
        """
        rows = [self._row(result) for result in results]
        return self.save_rows(rows)

    def save_rows(self, rows: Sequence[tuple[Any, ...]]) -> int:
        """Insert already-serialised rows in one transaction.

        Used by the single-writer service: the API process builds the same row
        it would have written locally, then ships it over loopback. Keeping the
        row shape here (not in the service) means a schema change cannot make
        the two paths disagree.

        ``/save`` is a privileged but still remote boundary: a caller could send
        12 well-shaped fields whose *types* are junk (``score="not-a-number"``),
        and the dashboard's ``float(r["score"])`` would then make every
        ``/api/stats`` and ``/metrics`` request fail forever. Validate the shape
        here as well as in the service so the audit trail cannot be poisoned.
        """
        if not rows:
            return 0
        for index, row in enumerate(rows):
            validate_run_row(row, index)
        # SQLite has exactly one writer, so a process-level lock is not a
        # bottleneck — it is what stops WAL's shared-memory file from being
        # initialised by several threads at once ("attempt to write a readonly
        # database") and stops writers from burning the busy timeout on each
        # other. Cross-process contention still retries below.
        with self._write_lock():
            for attempt in range(self._RETRIES):
                try:
                    with contextlib.closing(self._connect()) as conn, conn:
                        conn.executemany(_INSERT, rows)
                    return len(rows)
                except sqlite3.OperationalError as exc:
                    message = str(exc).lower()
                    retryable = "locked" in message or "readonly" in message or "busy" in message
                    if not retryable or attempt == self._RETRIES - 1:
                        raise StorageError(f"cannot save run: {_scrub_paths(str(exc))}") from exc
                    time.sleep(0.05 * (attempt + 1))
                except sqlite3.Error as exc:
                    raise StorageError(f"cannot save run: {_scrub_paths(str(exc))}") from exc
        raise StorageError("cannot save run: retries exhausted")

    @staticmethod
    def row_for(result: PlanResult) -> tuple[Any, ...]:
        """Public row projection for the remote single-writer path."""
        return RunStore._row(result)

    @staticmethod
    def _row(result: PlanResult) -> tuple[Any, ...]:
        trace, validation = result.trace, result.validation
        return (
            trace.run_id,
            trace.created_at,
            result.request.request_id,
            trace.provider,
            # The version that actually produced the plan. A per-request router
            # can differ from the provider's constructor value.
            trace.prompt_version_effective or trace.prompt_version,
            result.status,
            validation.score,
            int(validation.hard_pass),
            trace.repair_count,
            # Wall clock, not the sum of stage timers: this column backs the
            # latency dashboards, so it must match what a caller experiences.
            trace.wall_duration_ms or trace.total_duration_ms,
            trace.total_cost_cny,
            json.dumps(result.to_dict(), ensure_ascii=False),
        )

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        try:
            with contextlib.closing(self._connect()) as conn:
                rows = conn.execute(
                    """SELECT run_id, created_at, provider, prompt_version, score,
                              hard_pass, repair_count, duration_ms, cost_cny
                       FROM runs ORDER BY created_at DESC, run_id DESC LIMIT ?""",
                    (limit,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(f"cannot read runs: {exc}") from exc
        keys = (
            "run_id", "created_at", "provider", "prompt_version", "score",
            "hard_pass", "repair_count", "duration_ms", "cost_cny",
        )
        return [dict(zip(keys, row, strict=False)) for row in rows]

    def stats_rows(self, limit: int = 200) -> list[dict[str, Any]]:
        """Lightweight rows for the dashboard: no payload parsing.

        `/api/stats` used to load up to 1000 full JSON documents, parse them and
        aggregate in Python. The columns below are all the dashboard needs, so
        the query stays cheap as the history grows.
        """
        capped = min(max(limit, 1), 1000)
        keys = (
            "provider", "prompt_version", "status", "score", "hard_pass",
            "repairs", "duration_ms", "cost_cny",
        )
        try:
            with contextlib.closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT provider, prompt_version, status, score, hard_pass, "
                    "repair_count AS repairs, duration_ms, cost_cny "
                    "FROM runs ORDER BY created_at DESC, run_id DESC LIMIT ?",
                    (capped,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(f"cannot read run statistics: {exc}") from exc
        return [dict(zip(keys, row, strict=False)) for row in rows]

    def prune(self, keep_last: int) -> int:
        """Delete all but the newest N runs. Returns the number of rows removed."""
        if keep_last <= 0:
            return 0
        try:
            with self._write_lock():
                with contextlib.closing(self._connect()) as conn, conn:
                    cursor = conn.execute(
                        "DELETE FROM runs WHERE run_id NOT IN ("
                        "SELECT run_id FROM runs ORDER BY created_at DESC, run_id DESC LIMIT ?"
                        ")",
                        (keep_last,),
                    )
                    return cursor.rowcount
        except sqlite3.Error as exc:
            raise StorageError(f"cannot prune run history: {exc}") from exc

    def prune_older_than(self, days: int) -> int:
        """Delete runs created more than `days` days ago. Returns rows removed.

        `created_at` is a UTC ISO-8601 string with a fixed precision, so a
        lexicographic comparison is a chronological one. 0 disables pruning:
        an audit trail must never disappear because of an unset variable.
        """
        if days <= 0:
            return 0
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(
            timespec="seconds"
        )
        try:
            with self._write_lock():
                with contextlib.closing(self._connect()) as conn, conn:
                    cursor = conn.execute(
                        "DELETE FROM runs WHERE created_at < ?", (cutoff,)
                    )
                    return cursor.rowcount
        except sqlite3.Error as exc:
            raise StorageError(f"cannot prune run history: {exc}") from exc

    def recent_payloads(self, limit: int = 200) -> list[dict[str, Any]]:
        """Full stored results, newest first. Used by detail views."""
        capped = min(max(limit, 1), 1000)
        try:
            with contextlib.closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT payload FROM runs ORDER BY created_at DESC, run_id DESC LIMIT ?",
                    (capped,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(f"cannot read recent payloads: {exc}") from exc
        return [json.loads(row[0]) for row in rows]

    def count(self) -> int:
        """Cheap row count for live status; avoid the full summary aggregates."""
        try:
            with contextlib.closing(self._connect()) as conn:
                row = conn.execute("SELECT COUNT(*) FROM runs").fetchone()
        except sqlite3.Error as exc:
            raise StorageError(f"cannot count runs: {exc}") from exc
        return int(row[0]) if row else 0

    def get(self, run_id: str) -> dict[str, Any] | None:
        try:
            with contextlib.closing(self._connect()) as conn:
                row = conn.execute(
                    "SELECT payload FROM runs WHERE run_id = ?", (run_id,)
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError(f"cannot read run {run_id}: {exc}") from exc
        return json.loads(row[0]) if row else None

    def summary(self) -> dict[str, Any]:
        """All-time totals, with the same status accounting as the dashboard.

        Quality metrics are computed over `status='ok'` only: a provider 502
        is not a bad plan. `total_cost_cny` still covers every run, because a
        failed call was still billed.
        """
        try:
            with contextlib.closing(self._connect()) as conn:
                row = conn.execute(
                    """SELECT COUNT(*),
                              SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END),
                              SUM(CASE WHEN status='error' THEN 1 ELSE 0 END),
                              SUM(CASE WHEN status='infeasible' THEN 1 ELSE 0 END),
                              AVG(CASE WHEN status='ok' THEN score END),
                              SUM(CASE WHEN status='ok' THEN hard_pass ELSE 0 END),
                              AVG(CASE WHEN status='ok' THEN duration_ms END),
                              SUM(cost_cny)
                       FROM runs"""
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError(f"cannot summarise runs: {exc}") from exc
        total = row[0] or 0
        ok = row[1] or 0
        errors = row[2] or 0
        infeasible = row[3] or 0
        return {
            "total_runs": total,
            "ok_runs": ok,
            "error_runs": errors,
            "infeasible_runs": infeasible,
            "error_rate": round(errors / total, 4) if total else 0.0,
            "infeasible_rate": round(infeasible / total, 4) if total else 0.0,
            "avg_score": round(row[4] or 0.0, 4),
            "hard_pass_rate": round((row[5] or 0) / ok, 4) if ok else 0.0,
            "avg_duration_ms": round(row[6] or 0.0, 2),
            "avg_wall_ms": round(row[6] or 0.0, 2),
            "total_cost_cny": round(row[7] or 0.0, 6),
            # Unambiguous alias: this is LLM token spend, not the shooting
            # plan's price exposed by PlanResult.as_summary().
            "llm_cost_cny": round(row[7] or 0.0, 6),
        }


class RunSink(Protocol):
    """What ``run_plan(store=...)`` actually needs. Two implementations exist."""

    def save(self, result: PlanResult) -> str: ...


@dataclass
class WriterStats:
    submitted: int = 0
    written: int = 0
    failed: int = 0
    batches: int = 0
    max_batch: int = 0
    # Requests whose enqueue timed out and were written synchronously instead.
    # Non-zero means the writer is saturated; it is visible rather than silent.
    sync_fallbacks: int = 0
    # Critical-path split for a slow write: time waiting for the writer thread
    # versus time inside save_rows (lock/commit/fsync). Both are milliseconds
    # and both are maxima, because one 30s event matters more than an average.
    queue_wait_ms_max: float = 0.0
    write_ms_max: float = 0.0
    write_ms_last: float = 0.0
    slow_events: int = 0

    @property
    def pending(self) -> int:
        return max(0, self.submitted - self.written - self.failed)

    def to_dict(self) -> dict[str, int | float]:
        return {
            "submitted": self.submitted,
            "written": self.written,
            "failed": self.failed,
            "pending": self.pending,
            "batches": self.batches,
            "max_batch": self.max_batch,
            "sync_fallbacks": self.sync_fallbacks,
            "queue_wait_ms_max": round(self.queue_wait_ms_max, 2),
            "write_ms_max": round(self.write_ms_max, 2),
            "write_ms_last": round(self.write_ms_last, 2),
            "slow_events": self.slow_events,
        }


@dataclass
class _Pending:
    """A queued run plus an optional completion event for `batch` mode."""

    result: PlanResult | None = None
    row: tuple[Any, ...] | None = None
    done: threading.Event | None = None
    error: BaseException | None = None
    enqueued_at: float = field(default_factory=time.monotonic)


class RunWriter:
    """Write-behind queue with batching, for the run-history table.

    Why a thread and a queue rather than ``BackgroundTasks``: FastAPI's
    BackgroundTasks still runs *in the request's process* after the response is
    sent, so a crash loses the work just the same, and it offers no batching or
    back-pressure. A single writer thread per process also matches SQLite's
    single-writer reality: N request threads do not contend for the write lock,
    they hand rows to one thread that commits them in batches.

    Guarantees:
      * an accepted run is never silently dropped: a full queue falls back to a
        synchronous write and counts it;
      * ``flush()`` is what makes "written" observable, so tests and the load
        harness can distinguish "durable" from "accepted";
      * a hard kill can lose whatever is still queued. That window is bounded
        by (queue depth x flush interval) and measured, not hand-waved.
    """

    def __init__(
        self,
        store: RunStore,
        *,
        batch_size: int = 32,
        flush_interval: float = 0.02,
        max_queue: int = 2048,
        enqueue_timeout: float = 0.05,
        wait_timeout: float = 15.0,
    ) -> None:
        self.store = store
        self.batch_size = max(1, batch_size)
        self.flush_interval = max(0.001, flush_interval)
        self.enqueue_timeout = max(0.0, enqueue_timeout)
        self.wait_timeout = max(0.1, wait_timeout)
        self.stats = WriterStats()
        self._queue: queue.Queue[_Pending] = queue.Queue(maxsize=max(1, max_queue))
        self._stopping = threading.Event()
        self._closed = False
        self._lock = threading.Lock()
        self._thread = threading.Thread(
            target=self._loop, name="shotplan-run-writer", daemon=True
        )
        self._thread.start()
        self._last_watchdog = 0.0
        self._watchdog = threading.Thread(
            target=self._watch, name="shotplan-run-watchdog", daemon=True
        )
        self._watchdog.start()

    # -- public API ---------------------------------------------------------
    def save(self, result: PlanResult) -> str:
        """Same signature as ``RunStore.save`` so the pipeline cannot tell."""
        self.submit(result)
        return result.trace.run_id

    def submit(self, result: PlanResult, wait: bool = False) -> bool:
        """Enqueue a run. Returns False when it had to be written synchronously.

        `wait=True` is the `batch` persistence mode: the caller blocks until the
        queued row is committed (or the write fails), so the durability promise
        still holds while concurrent requests share one commit.
        """
        pending = _Pending(result=result, done=threading.Event() if wait else None)
        return self._submit_pending(pending)

    def submit_row(self, row: tuple[Any, ...], wait: bool = True) -> bool:
        """Enqueue an already-serialised row (single-writer service path)."""
        pending = _Pending(row=row, done=threading.Event() if wait else None)
        return self._submit_pending(pending)

    def _submit_pending(self, pending: _Pending) -> bool:
        with self._lock:
            closed = self._closed
        if closed:
            # A late submit (shutdown race, background task) would sit in a
            # queue whose thread has already exited — accepted, never written,
            # and invisible. Write it inline instead: slower, but durable.
            return self._write_inline(pending)
        try:
            self._queue.put(pending, timeout=self.enqueue_timeout)
        except queue.Full:
            return self._write_inline(pending)
        with self._lock:
            self.stats.submitted += 1
        if pending.done is not None:
            if not pending.done.wait(timeout=self.wait_timeout):
                raise StorageError(
                    f"timed out after {self.wait_timeout:g}s waiting for run write; "
                    "the row may still be committed later, so check /api/runs"
                )
            if pending.error is not None:
                raise StorageError(f"run write failed: {pending.error}") from pending.error
        return True

    def _write_inline(self, pending: _Pending) -> bool:
        """Queue is closed/full: write now, and still satisfy a waiting caller."""
        try:
            if pending.row is not None:
                self.store.save_rows([pending.row])
            else:
                assert pending.result is not None
                self.store.save(pending.result)
        except StorageError as exc:
            with self._lock:
                self.stats.submitted += 1
                self.stats.failed += 1
            if pending.done is not None:
                pending.error = exc
                pending.done.set()
            raise
        with self._lock:
            self.stats.sync_fallbacks += 1
            self.stats.submitted += 1
            self.stats.written += 1
        if pending.done is not None:
            pending.done.set()
        return False

    def save_wait(self, result: PlanResult) -> str:
        """Durable batched save: returns only after the row is committed."""
        self.submit(result, wait=True)
        return result.trace.run_id

    def flush(self, timeout: float = 5.0) -> bool:
        """Block until every submitted row is committed (or timeout)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if self.stats.pending == 0:
                    return True
            time.sleep(0.005)
        with self._lock:
            return self.stats.pending == 0

    def close(self, timeout: float = 10.0) -> bool:
        """Stop the thread after draining. Idempotent."""
        with self._lock:
            if self._closed:
                return True
        self._stopping.set()
        drained = self.flush(timeout)
        self._thread.join(timeout=timeout)
        self._watchdog.join(timeout=1.0)
        with self._lock:
            self._closed = True
        return drained

    @property
    def pending(self) -> int:
        with self._lock:
            return self.stats.pending

    # -- internals ----------------------------------------------------------
    def _watch(self) -> None:
        """Log when a row sits in the queue far longer than a normal commit.

        The writer thread only measures queue_wait after it picks a batch up.
        A 30s stall before that point leaves no trace, which is exactly what
        the 2026-11-26 runs showed. This watchdog sees the queue itself and
        also records process CPU, so a suspended process is distinguishable
        from a slow SQLite call.
        """
        while not self._stopping.wait(0.5):
            slow_log = os.environ.get("SHOTPLAN_WRITER_LOG", "")
            if not slow_log:
                continue
            now = time.monotonic()
            if now - self._last_watchdog < 5.0:
                continue
            with self._queue.mutex:
                pending = list(self._queue.queue)
            if not pending:
                continue
            oldest = max(0.0, (now - min(p.enqueued_at for p in pending)) * 1000)
            if oldest < 2000:
                continue
            self._last_watchdog = now
            try:
                with open(f"{slow_log}.{os.getpid()}", "a", encoding="utf-8") as fh:
                    fh.write(
                        json.dumps(
                            {
                                "watchdog": True,
                                "queue_age_ms": round(oldest, 1),
                                "queue_size": len(pending),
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

    def _loop(self) -> None:
        while True:
            batch = self._collect()
            if batch:
                self._write(batch)
                continue
            if self._stopping.is_set() and self._queue.empty():
                return

    def _collect(self) -> list[_Pending]:
        batch: list[_Pending] = []
        try:
            # The first item waits up to flush_interval: that is the batching
            # window which turns N commits into one. Everything after it is
            # taken without waiting, so backlog is drained at full speed.
            batch.append(self._queue.get(timeout=self.flush_interval))
        except queue.Empty:
            return batch
        while len(batch) < self.batch_size:
            try:
                batch.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return batch

    def _write(self, batch: list[_Pending]) -> None:
        # One retry, then give up on this batch: most failures here are a
        # transient lock or a momentarily unavailable disk, and retrying is
        # cheaper than losing rows. A persistent failure must not kill the
        # thread — the API stays up and the count is exposed via /api/config.
        results = [p.result for p in batch if p.result is not None]
        rows = [p.row for p in batch if p.row is not None]
        write_started = time.perf_counter()
        queue_wait_ms = max(0.0, (write_started - min(p.enqueued_at for p in batch)) * 1000)
        attempts = 0
        for attempt in range(2):
            attempts = attempt + 1
            try:
                if rows and not results:
                    self.store.save_rows(rows)
                elif results and not rows:
                    self.store.save_many(results)
                else:
                    merged: list[tuple[Any, ...]] = []
                    for pending in batch:
                        if pending.row is not None:
                            merged.append(pending.row)
                        else:
                            assert pending.result is not None
                            merged.append(RunStore.row_for(pending.result))
                    self.store.save_rows(merged)
            except StorageError as exc:
                if attempt:
                    with self._lock:
                        self.stats.failed += len(batch)
                    for pending in batch:
                        if pending.done is not None:
                            pending.error = exc
                            pending.done.set()
                    logger.warning(
                        "write-behind batch of %d run(s) failed: %s", len(batch), exc
                    )
                    return
                time.sleep(0.05)
                continue
            write_ms = (time.perf_counter() - write_started) * 1000
            with self._lock:
                self.stats.written += len(batch)
                self.stats.batches += 1
                self.stats.max_batch = max(self.stats.max_batch, len(batch))
                self.stats.queue_wait_ms_max = max(
                    self.stats.queue_wait_ms_max, queue_wait_ms
                )
                self.stats.write_ms_max = max(self.stats.write_ms_max, write_ms)
                self.stats.write_ms_last = write_ms
                if queue_wait_ms >= 1000 or write_ms >= 1000:
                    self.stats.slow_events += 1
                    slow_log = os.environ.get("SHOTPLAN_WRITER_LOG", "")
                    if slow_log:
                        try:
                            with open(
                                f"{slow_log}.{os.getpid()}", "a", encoding="utf-8"
                            ) as fh:
                                fh.write(
                                    json.dumps(
                                        {
                                            "batch": len(batch),
                                            "queue_wait_ms": round(queue_wait_ms, 1),
                                            "write_ms": round(write_ms, 1),
                                            "attempts": attempts,
                                            "pid": os.getpid(),
                                        },
                                        ensure_ascii=False,
                                    )
                                    + "\n"
                                )
                        except OSError:
                            pass
            for pending in batch:
                if pending.done is not None:
                    pending.done.set()
            return


class WaitingRunWriter:
    """Adapter for `batch` mode: same `save()` as a store, but waits for commit."""

    def __init__(self, writer: RunWriter) -> None:
        self.writer = writer

    def save(self, result: PlanResult) -> str:
        return self.writer.save_wait(result)


_WRITERS: dict[str, RunWriter] = {}
_WRITERS_LOCK = threading.Lock()


def get_writer(store: RunStore) -> RunWriter:
    """One writer per database path per process.

    A process-wide singleton matters: the API builds a store per request, and
    a writer per request would mean one thread and one queue per request,
    which is strictly worse than writing synchronously. Keyed by resolved path
    so a temp database in a test does not inherit the production writer.
    """
    key = str(Path(store.path).resolve())
    with _WRITERS_LOCK:
        writer = _WRITERS.get(key)
        if writer is None:
            writer = RunWriter(store)
            _WRITERS[key] = writer
        return writer


def close_all_writers(timeout: float = 10.0) -> None:
    with _WRITERS_LOCK:
        writers = list(_WRITERS.values())
        _WRITERS.clear()
    for writer in writers:
        writer.close(timeout=timeout)


atexit.register(close_all_writers)
