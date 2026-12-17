"""Boundary hardening: error text, top-level fallback, repair visibility, locks."""

from __future__ import annotations

import io
import urllib.error
import urllib.request

import pytest

from shotplan.agents.base import GenerationResult
from shotplan.agents.mock import MockProvider
from shotplan.agents.openai_compatible import OpenAICompatibleProvider
from shotplan.config import Settings
from shotplan.domain.errors import ProviderError
from shotplan.domain.models import PlanRequest
from shotplan.pipeline import run_plan
from shotplan.storage import RunStore


def _settings(**overrides) -> Settings:
    base = {
        "provider": "openai_compatible",
        "llm_base_url": "https://user:token@example.invalid/v1/chat",
        "llm_api_key": "sk-real-secret-value",
        "llm_model": "fake-model",
    }
    base.update(overrides)
    return Settings(**base)


def test_provider_error_strips_credentials_and_url_path(monkeypatch):
    provider = OpenAICompatibleProvider(_settings())

    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url,
            502,
            "bad gateway",
            {},
            io.BytesIO(b'{"error":"sk-abcdefghijklmnop failed"}'),
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ProviderError) as caught:
        provider._post({}, 1)

    message = str(caught.value)
    assert "sk-abcdefghijklmnop" not in message
    assert "sk-real-secret-value" not in message
    assert "/v1/chat" not in message
    assert "user:token@" not in message
    assert "example.invalid" in message
    assert "HTTP 502" in message


def test_unexpected_pipeline_exception_becomes_error_result_not_500(monkeypatch):
    import shotplan.pipeline as pipeline

    def broken(*args, **kwargs):
        raise RuntimeError("knowledge lookup exploded")

    monkeypatch.setattr(pipeline, "check_feasibility", broken)
    result = run_plan(PlanRequest(), max_repairs=0)
    assert result.status == "error"
    assert result.validation.hard_pass is False
    assert any("PIPELINE_ERROR" == issue.code for issue in result.validation.issues)
    assert "RuntimeError" in result.validation.issues[0].message


def test_failed_repair_is_visible_instead_of_a_silent_ok():
    class RepairFails:
        name = "fake"
        prompt_version = "planner-v2"

        def generate(self, request, context, repair_hint=None) -> GenerationResult:
            if repair_hint:
                raise ProviderError("repair provider down")
            return MockProvider("naive").generate(request, context)

    result = run_plan(
        PlanRequest(),
        provider=RepairFails(),
        settings=Settings(provider="mock", max_repairs=1),
        max_repairs=1,
    )
    codes = {issue.code for issue in result.validation.issues}
    assert result.status == "ok", "a failed repair is a degradation, not an outage"
    assert "REPAIR_FAILED" in codes, "a swallowed repair must be marked"
    assert any(issue.severity == "soft" and issue.code == "REPAIR_FAILED"
               for issue in result.validation.issues)


def test_write_locks_are_scoped_to_each_database_file(tmp_path):
    first = RunStore(tmp_path / "a.db")
    second = RunStore(tmp_path / "b.db")
    again = RunStore(tmp_path / "a.db")
    assert first._write_lock() is not second._write_lock()
    assert first._write_lock() is again._write_lock()


def test_snapshot_hygiene_gate_catches_new_but_not_legacy():
    import scripts.check_snapshot_hygiene as hygiene

    problems, scanned, legacy_hits = hygiene.audit()
    assert scanned >= 8
    assert legacy_hits >= 1, "the two historical snapshots must be explicitly declared"
    assert problems == [], problems

    assert hygiene.FULL_URL.search("HTTP 502 from https://relay.example/v1/chat: boom")
    assert hygiene.SECRET.search("Authorization: Bearer abcdefghijklmnop")
    assert not hygiene.FULL_URL.search("HTTP 502 from relay.example: boom")


def test_doc_flags_gate_reads_both_citation_forms():
    """`plan --ir` was documented for weeks before the flag existed.

    The gate is only worth its runtime if it sees the bare code-span form too:
    FRAMEWORK.md wrote `plan --ir`, not `python -m shotplan.cli plan --ir`, so a
    prefix-only matcher would have missed the one citation that was wrong.
    """
    import scripts.check_doc_flags as flags

    known = flags.parser_flags()
    assert "plan" in known and "--ir" in known["plan"]

    bare = flags.citations("- `plan --ir` 只读输出", known)
    assert ("plan", "--ir") in [(sub, flag) for sub, flag, _ in bare]

    full = flags.citations("| x | `python -m shotplan.cli plan --ir` |", known)
    assert ("plan", "--ir") in [(sub, flag) for sub, flag, _ in full]

    # A flag that is not on the parser must still be reported, not filtered out.
    bogus = flags.citations("- `plan --not-a-real-flag`", known)
    assert ("plan", "--not-a-real-flag") in [(sub, flag) for sub, flag, _ in bogus]


def test_doc_flags_gate_is_green_on_the_real_repository():
    import scripts.check_doc_flags as flags

    problems, scanned, cited = flags.audit()
    assert scanned >= 100
    assert cited >= 30
    assert problems == [], problems


def test_disk_full_does_not_veto_a_valid_plan():
    """_safe_save used to catch only StorageError; ENOSPC escaped as OSError."""
    import errno

    from shotplan.pipeline import _safe_save

    class FullDisk:
        def save(self, result):
            raise OSError(errno.ENOSPC, "No space left on device")

    result = run_plan(PlanRequest(), max_repairs=0)
    assert result.status == "ok"
    _safe_save(FullDisk(), result)
    assert result.status == "ok", "a valid plan must survive a full disk"
    assert any(issue.code == "PERSISTENCE_FAILED" and issue.severity == "soft"
               for issue in result.validation.issues)


def test_the_repository_stores_one_line_ending_per_file():
    """`git status` reported 192 modified files while `git diff` showed 35.

    Windows `write_text` turns `\\n` into `\\r\\n` unless given `newline="\\n"`;
    `core.autocrlf` then hid the change from `git diff` while `git status` kept
    comparing stat sizes. The gate makes the next occurrence fail loudly instead
    of costing another afternoon.
    """
    import scripts.check_line_endings as endings

    problems, scanned = endings.audit()
    assert scanned > 500, "git ls-files --eol should see the whole repository"
    assert problems == [], problems
    assert endings.untracked_generated_docs() == []


def test_line_ending_gate_flags_drift_and_respects_the_declared_exceptions(monkeypatch):
    import scripts.check_line_endings as endings

    fake = "\n".join([
        "i/lf    w/crlf  attr/                 \tdocs/drifted.md",
        "i/lf    w/lf    attr/                 \tdocs/fine.md",
        "i/crlf  w/crlf  attr/                 \tdocs/mutation-report.md",
        "i/crlf  w/lf    attr/                 \tdocs/mutation-report.md",
        "i/none  w/none  attr/                 \tvar/ignored.db",
    ]) + "\n"
    monkeypatch.setattr(endings, "_git", lambda *args: fake)
    monkeypatch.setattr(endings, "untracked_generated_docs", lambda: [])

    problems, scanned = endings.audit()
    assert scanned == 4, "the .db row carries no ending and must be skipped"
    assert any("docs/drifted.md" in p and "index=lf worktree=crlf" in p for p in problems)
    assert not any("docs/fine.md" in p for p in problems)
    assert any("docs/mutation-report.md" in p for p in problems), (
        "a by-design CRLF file that lost its CRLF still has to be reported"
    )

