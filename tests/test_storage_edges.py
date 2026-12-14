"""Edge-case coverage for RunStore / RunWriter error and logging paths.

The happy paths live in test_storage.py / test_write_behind.py; this file
targets the defensive branches: row validation, retry handling, read-time
SQLite failures, the inline fallback, the watchdog and slow-write logging.
"""

import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest

import shotplan.storage as storage_mod
from shotplan.agents import MockProvider
from shotplan.domain.errors import StorageError
from shotplan.domain.models import PlanRequest
from shotplan.pipeline import run_plan
from shotplan.storage import RunStore, RunWriter, _Pending, validate_run_row

ROW = (
    "run-1",
    "2026-10-04T10:00:00",
    "xian",
    "tang",
    "good",
    "public",
    570,
    3,
    2,
    0.78375,
    1,
    "{}",
)


def _result() -> object:
    return run_plan(PlanRequest(hours=4), provider=MockProvider("good"), max_repairs=0)


# --- validate_run_row -------------------------------------------------------


def test_validate_run_row_rejects_non_string_field():
    row = list(ROW)
    row[0] = 123
    with pytest.raises(StorageError, match="must be a string"):
        validate_run_row(tuple(row))


def test_validate_run_row_rejects_bool_in_numeric_field():
    row = list(ROW)
    row[6] = True
    with pytest.raises(StorageError, match="must be a number"):
        validate_run_row(tuple(row))


def test_validate_run_row_rejects_non_finite_number():
    row = list(ROW)
    row[6] = float("nan")
    with pytest.raises(StorageError, match="must be finite"):
        validate_run_row(tuple(row))


def test_validate_run_row_rejects_bool_in_count_field():
    row = list(ROW)
    row[7] = True
    with pytest.raises(StorageError, match="must be an integer"):
        validate_run_row(tuple(row))


def test_validate_run_row_rejects_wrong_width():
    with pytest.raises(StorageError, match="has 11 fields"):
        validate_run_row(ROW[:11])


# --- _identity ---------------------------------------------------------------


def test_identity_is_none_for_empty_file(tmp_path):
    path = tmp_path / "empty.db"
    path.write_text("")
    assert RunStore._identity(path) is None


def test_identity_is_none_for_missing_file(tmp_path):
    assert RunStore._identity(tmp_path / "missing.db") is None


# --- save_rows ---------------------------------------------------------------


def test_save_rows_empty_is_a_noop(tmp_path):
    assert RunStore(tmp_path / "db.db").save_rows([]) == 0


def test_save_rows_retries_transient_lock(tmp_path):
    store = RunStore(tmp_path / "db.db")
    calls = {"n": 0}
    real_connect = store._connect

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_connect()

    store._connect = flaky
    try:
        assert store.save_rows([ROW]) == 1
    finally:
        store._connect = real_connect


def test_save_rows_raises_on_non_retryable_failure(tmp_path):
    store = RunStore(tmp_path / "db.db")

    def broken():
        raise sqlite3.OperationalError("no such table: runs")

    store._connect = broken
    with pytest.raises(StorageError, match="cannot save run"):
        store.save_rows([ROW])


def test_save_rows_raises_on_sqlite_error(tmp_path):
    store = RunStore(tmp_path / "db.db")

    def broken():
        raise sqlite3.DatabaseError("file is not a database")

    store._connect = broken
    with pytest.raises(StorageError, match="cannot save run"):
        store.save_rows([ROW])


# --- read-path SQLite failures -----------------------------------------------


@pytest.fixture
def corrupt_store(tmp_path, monkeypatch):
    store = RunStore(tmp_path / "init.db")
    bad = tmp_path / "bad.db"
    bad.write_text("this is not a sqlite database")
    monkeypatch.setattr(store, "_connect", lambda: sqlite3.connect(bad))
    return store


def test_recent_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot read runs"):
        corrupt_store.recent(5)


def test_stats_rows_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot read run statistics"):
        corrupt_store.stats_rows()


def test_recent_payloads_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot read recent payloads"):
        corrupt_store.recent_payloads(5)


def test_count_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot count"):
        corrupt_store.count()


def test_get_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot read run run-1"):
        corrupt_store.get("run-1")


def test_summary_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot summarise"):
        corrupt_store.summary()


def test_prune_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot prune"):
        corrupt_store.prune(10)


def test_prune_older_than_raises_on_unreadable_db(corrupt_store):
    with pytest.raises(StorageError, match="cannot prune"):
        corrupt_store.prune_older_than(30)


# --- _write_inline ------------------------------------------------------------


def test_write_inline_success_marks_sync_fallback(tmp_path):
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store)
    pending = _Pending(result=_result(), done=threading.Event())
    assert writer._write_inline(pending) is False
    pending.done.wait(timeout=5)
    assert store.summary()["total_runs"] == 1


def test_write_inline_failure_propagates_to_caller(tmp_path):
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store)

    def broken(result):
        raise StorageError("simulated disk failure")

    store.save = broken
    pending = _Pending(result=_result())
    with pytest.raises(StorageError, match="simulated disk failure"):
        writer._write_inline(pending)


def test_write_inline_after_close_still_writes(tmp_path):
    # A late submit on a closed writer must be durable, not silently dropped.
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store)
    writer.close()
    result = _result()
    assert writer.submit(result, wait=True) is False
    assert store.summary()["total_runs"] == 1


# --- _write mixed batch -------------------------------------------------------


def test_write_merges_row_and_result_in_one_batch(tmp_path):
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store, flush_interval=5.0)
    result = _result()
    writer._write(
        [
            _Pending(row=store.row_for(result)),
            _Pending(result=result),
        ]
    )
    assert writer.pending == 0
    assert store.summary()["total_runs"] == 1
    writer.close()


# --- flush timeout -------------------------------------------------------------


def test_flush_timeout_returns_false(tmp_path, monkeypatch):
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store, batch_size=64, flush_interval=5.0)
    monkeypatch.setattr(writer, "_write", lambda batch: time.sleep(0.5))
    try:
        writer.submit(_result(), wait=False)
        assert writer.flush(timeout=0.1) is False
    finally:
        writer.close()


# --- watchdog / slow-write logging ---------------------------------------------


def _stale_pending(age_seconds: float) -> _Pending:
    return _Pending(result=_result(), enqueued_at=time.monotonic() - age_seconds)


def test_watchdog_logs_slow_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOTPLAN_WRITER_LOG", str(tmp_path / "writer.log"))
    # Patch the class, not the instance: the writer thread is already inside
    # its first _collect() call by the time the constructor returns, so an
    # instance patch races the thread and the row sometimes gets drained before
    # the watchdog can sample the queue.
    gate = threading.Event()
    real_collect = RunWriter._collect

    def blocked_collect(self):
        gate.wait(timeout=5.0)
        return real_collect(self)

    monkeypatch.setattr(RunWriter, "_collect", blocked_collect)
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store, flush_interval=0.05)
    writer._last_watchdog = 0.0
    writer._queue.put(_stale_pending(3.0))
    watched = tmp_path / f"writer.log.{os.getpid()}"
    try:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if watched.exists() and '"watchdog": true' in watched.read_text(
                encoding="utf-8"
            ):
                break
            time.sleep(0.05)
        assert watched.exists()
        assert '"watchdog": true' in watched.read_text(encoding="utf-8")
    finally:
        gate.set()
        writer.close()


def test_slow_write_is_logged(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOTPLAN_WRITER_LOG", str(tmp_path / "writer.log"))
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store, flush_interval=5.0)
    real = time.perf_counter
    clock = [real()]

    def fast_forward():
        clock[0] += 2.0
        return clock[0]

    monkeypatch.setattr(storage_mod.time, "perf_counter", fast_forward)
    try:
        writer._write([_stale_pending(2.0)])
        logged = tmp_path / f"writer.log.{os.getpid()}"
        assert logged.exists()
        assert '"queue_wait_ms"' in logged.read_text(encoding="utf-8")
    finally:
        writer.close()


def test_slow_write_log_failure_is_swallowed(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOTPLAN_WRITER_LOG", str(tmp_path / "writer.log"))
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store, flush_interval=5.0)
    real = time.perf_counter
    clock = [real()]

    def fast_forward():
        clock[0] += 2.0
        return clock[0]

    def refusing_open(*args, **kwargs):
        raise OSError("log device is gone")

    monkeypatch.setattr(storage_mod.time, "perf_counter", fast_forward)
    # Logging is diagnostics, never part of the durability contract: a full
    # disk on the log must not fail the write that already committed.
    module_open = storage_mod.__dict__.get("open")
    storage_mod.open = refusing_open  # type: ignore[attr-defined]
    try:
        writer._write([_stale_pending(2.0)])
        assert writer.stats.slow_events == 1
    finally:
        if module_open is None:
            storage_mod.__dict__.pop("open", None)
        else:
            storage_mod.open = module_open  # type: ignore[attr-defined]
        writer.close()


def test_watchdog_skips_young_and_throttled_queues(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOTPLAN_WRITER_LOG", str(tmp_path / "writer.log"))
    gate = threading.Event()
    real_collect = RunWriter._collect

    def blocked_collect(self):
        gate.wait(timeout=5.0)
        return real_collect(self)

    monkeypatch.setattr(RunWriter, "_collect", blocked_collect)
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store, flush_interval=0.05)
    writer._last_watchdog = 0.0
    pending = _Pending(row=store.row_for(_result()))
    writer._queue.put(pending)
    watched = tmp_path / f"writer.log.{os.getpid()}"
    try:
        # A row younger than 2s is normal batching latency, not a stall.
        time.sleep(0.7)
        assert not watched.exists()
        # Age the same row past the threshold but keep the 5s throttle fresh:
        # the watchdog checks the throttle before it samples the queue.
        pending.enqueued_at = time.monotonic() - 3.0
        writer._last_watchdog = time.monotonic()
        time.sleep(0.7)
        assert not watched.exists()
        # Clearing the throttle must produce the line: the watchdog is alive,
        # so the two silent passes above are skips and not a dead thread.
        writer._last_watchdog = 0.0
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if watched.exists() and '"watchdog": true' in watched.read_text(
                encoding="utf-8"
            ):
                break
            time.sleep(0.05)
        assert '"watchdog": true' in watched.read_text(encoding="utf-8")
    finally:
        gate.set()
        writer.close()


def test_watchdog_write_failure_is_swallowed(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOTPLAN_WRITER_LOG", str(tmp_path / "writer.log"))
    gate = threading.Event()
    real_collect = RunWriter._collect

    def blocked_collect(self):
        gate.wait(timeout=5.0)
        return real_collect(self)

    def refusing_open(*args, **kwargs):
        raise OSError("log device is gone")

    monkeypatch.setattr(RunWriter, "_collect", blocked_collect)
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store, flush_interval=0.05)
    writer._last_watchdog = 0.0
    writer._queue.put(_stale_pending(3.0))
    module_open = storage_mod.__dict__.get("open")
    storage_mod.open = refusing_open  # type: ignore[attr-defined]
    try:
        # The watchdog stamps the attempt before it writes, so an unwritable
        # log marks the pass and must not kill the monitoring thread.
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and writer._last_watchdog == 0.0:
            time.sleep(0.05)
        assert writer._last_watchdog > 0.0
        assert not (tmp_path / f"writer.log.{os.getpid()}").exists()
    finally:
        if module_open is None:
            storage_mod.__dict__.pop("open", None)
        else:
            storage_mod.open = module_open  # type: ignore[attr-defined]
        gate.set()
        writer.close()


def test_save_rows_raises_when_retries_are_disabled(tmp_path):
    store = RunStore(tmp_path / "db.db")
    # Defensive guard: with no retries the loop body never runs, so the raise
    # after the loop is the only thing standing between a caller and a row
    # that was neither written nor reported as failed.
    store._RETRIES = 0  # type: ignore[attr-defined]
    with pytest.raises(StorageError, match="retries exhausted"):
        store.save_rows([ROW])


def test_prune_zero_or_negative_keeps_everything(tmp_path):
    store = RunStore(tmp_path / "db.db")
    store.save_rows([ROW])
    # 0 disables pruning: an unset retention variable must not wipe history.
    assert store.prune(0) == 0
    assert store.prune(-5) == 0
    assert store.summary()["total_runs"] == 1


def test_identity_is_none_when_filesystem_reports_no_inode(tmp_path, monkeypatch):
    class _NoInode:
        st_size = 4096
        st_ino = 0
        st_dev = 7

    # Filesystems that do not report an inode cannot tell a replaced database
    # from the original, so the identity cache must refuse to trust the entry.
    monkeypatch.setattr(Path, "stat", lambda self, **kwargs: _NoInode())
    assert RunStore._identity(tmp_path / "db.db") is None


def test_write_inline_writes_prebuilt_row(tmp_path):
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store)
    writer.close()
    # The API process builds the row itself and ships it: the inline fallback
    # must accept that shape, not only a PlanResult.
    pending = _Pending(row=store.row_for(_result()), done=threading.Event())
    assert writer._write_inline(pending) is False
    assert pending.done.is_set()
    assert store.summary()["total_runs"] == 1


def test_write_inline_failure_wakes_a_waiting_caller(tmp_path):
    store = RunStore(tmp_path / "db.db")
    writer = RunWriter(store)

    def broken(result):
        raise StorageError("simulated disk failure")

    store.save = broken
    done = threading.Event()
    pending = _Pending(result=_result(), done=done)
    with pytest.raises(StorageError, match="simulated disk failure"):
        writer._write_inline(pending)
    # A caller blocked on `done` must learn the write failed instead of
    # waiting out the whole timeout.
    assert done.is_set()
    assert isinstance(pending.error, StorageError)
    writer.close()


# --- scrub ---------------------------------------------------------------------


def test_scrub_paths_strips_local_absolute_paths():
    from shotplan.storage import _scrub_paths

    scrubbed = _scrub_paths("cannot save run: C:\\Users\\someone\\shotplan.db is locked")
    assert "C:\\Users" not in scrubbed
    assert "<path>" in scrubbed
