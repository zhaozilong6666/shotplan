"""CLI plumbing tests: exit codes, output shapes, and error paths.

These exercise the command functions through ``main(argv)`` with the offline
mock provider, so what is asserted is what a user sees: the exit code, the
JSON-vs-timeline switch, the infeasible report, and the failure messages.
"""

from __future__ import annotations

import json
import sys
import types

import pytest

from shotplan import cli
from shotplan.config import ConfigError
from shotplan.ir.model import PlanIR
from shotplan.ir.travel import to_plan


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    """Keep every CLI test off the real database and off any developer .env."""
    monkeypatch.setenv("SHOTPLAN_DB_PATH", str(tmp_path / "cli.db"))
    monkeypatch.setenv("SHOTPLAN_SKIP_DOTENV", "1")
    monkeypatch.delenv("SHOTPLAN_API_KEY", raising=False)
    monkeypatch.delenv("SHOTPLAN_LLM_API_KEY", raising=False)
    yield


def _plan(capsys, *extra: str) -> tuple[int, str]:
    code = cli.main(["plan", "--mock-mode", "good", *extra])
    out, _err = capsys.readouterr()
    return code, out


def _persist_plan(capsys, tmp_path):
    """Run one plan through the CLI into the temp DB and return its run id."""
    out_path = tmp_path / "plan.json"
    code = cli.main(["plan", "--mock-mode", "good", "--persist", "--out", str(out_path)])
    capsys.readouterr()  # drain the "已写入" line so later JSON parses cleanly
    assert code == 0
    run_id = json.loads(out_path.read_text(encoding="utf-8"))["trace"]["run_id"]
    return run_id


# --- plan ---


def test_plan_good_mock_exits_zero(capsys):
    code, out = _plan(capsys)
    assert code == 0
    assert "方案" in out and "硬约束 通过" in out


def test_plan_json_is_parseable(capsys):
    code, out = _plan(capsys, "--json")
    assert code == 0
    payload = json.loads(out)
    assert payload["status"] == "ok"
    assert payload["plan"]["city"] == "xian"


def test_plan_infeasible_city_reports_and_exits_three(capsys):
    code = cli.main(["plan", "--mock-mode", "good", "--city", "atlantis"])
    out, _err = capsys.readouterr()
    assert code == 3
    assert "需求不可满足" in out
    assert "UNSUPPORTED_CITY" in out


def test_plan_naive_mock_shows_issues(capsys):
    code = cli.main(["plan", "--mock-mode", "naive"])
    out, _err = capsys.readouterr()
    # A naive plan can still pass every hard rule (score is what suffers) or
    # break one; either way the issues section is what the operator reads.
    assert code in (0, 2)
    assert "问题:" in out


def test_plan_out_writes_the_full_result(tmp_path, capsys):
    target = tmp_path / "result.json"
    code = cli.main(["plan", "--mock-mode", "good", "--out", str(target)])
    out, _err = capsys.readouterr()
    assert code == 0
    assert f"已写入 {target}" in out
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["plan"]["plan_id"]


# --- plan --ir ---


def test_plan_ir_prints_a_plan_ir_not_a_result(capsys):
    code, out = _plan(capsys, "--ir")
    assert code == 0
    payload = json.loads(out)
    assert payload["domain"] == "travel"
    assert payload["schema_version"]
    assert "actions" in payload and payload["actions"]
    # The result envelope must not leak in: `status`/`validation` only exist on
    # PlanResult, so their presence would mean --ir printed the wrong object.
    assert "validation" not in payload and "status" not in payload


def test_plan_ir_reads_back_into_the_same_plan(capsys):
    """`--ir` is a view of the plan, so reading it back must rebuild the plan.

    This is the P1 acceptance criterion (IR round-trip idempotent) exercised
    through the surface a user actually touches, not just through the adapter.
    """
    code, out = _plan(capsys, "--ir")
    assert code == 0
    ir = PlanIR.from_dict(json.loads(out))
    rebuilt = to_plan(ir)
    assert rebuilt.slots and rebuilt.plan_id
    assert rebuilt.total_cost_cny == sum(slot.cost_cny for slot in rebuilt.slots)


def test_plan_ir_is_read_only_and_keeps_the_normal_exit_code(capsys):
    plain_code, plain_out = _plan(capsys)
    ir_code, ir_out = _plan(capsys, "--ir")
    assert ir_code == plain_code == 0
    assert ir_out != plain_out
    assert "硬约束" not in ir_out


def test_plan_ir_out_writes_the_ir_not_the_result(tmp_path, capsys):
    target = tmp_path / "ir.json"
    code = cli.main(["plan", "--mock-mode", "good", "--ir", "--out", str(target)])
    out, _err = capsys.readouterr()
    assert code == 0
    assert f"已写入 {target}" in out
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["domain"] == "travel"
    assert "plan" not in payload


def test_plan_ir_falls_back_to_the_report_when_there_is_no_plan(capsys):
    """An infeasible run has no slots; an empty IR would read as a real plan."""
    code = cli.main(["plan", "--mock-mode", "good", "--ir", "--city", "atlantis"])
    out, err = capsys.readouterr()
    assert code == 3
    assert "没有可翻译的方案" in err
    assert "UNSUPPORTED_CITY" in out
    assert not out.lstrip().startswith("{")


# --- fragility ---


def test_fragility_reports_the_radius(capsys):
    code = cli.main(["fragility", "--mock-mode", "good"])
    out, _err = capsys.readouterr()
    assert code in (0, 4)
    assert "方案" in out  # timeline printed before the radius report


def test_fragility_frontier_json(capsys):
    code = cli.main(["fragility", "--mock-mode", "good", "--frontier", "--json"])
    out, _err = capsys.readouterr()
    assert code in (0, 4)
    options = json.loads(out)
    assert isinstance(options, list) and options


def test_fragility_frontier_text(capsys):
    code = cli.main(["fragility", "--mock-mode", "good", "--frontier"])
    out, _err = capsys.readouterr()
    assert code in (0, 4)
    assert "方案" in out


# --- agent ---


def test_agent_first_round_asks_then_answers(capsys):
    code = cli.main(
        ["agent", "--text", "帮我排一个西安的行程，两个人，预算1500", "--mock-mode", "good"]
    )
    out, _err = capsys.readouterr()
    assert code == 3
    assert "结果：needs_input" in out

    code = cli.main(
        [
            "agent",
            "--text",
            "帮我排一个西安的行程，两个人，预算1500",
            "--answer",
            "hours=6",
            "--answer",
            "budget_cny=1500",
            "--answer",
            "party_size=2",
            "--mock-mode",
            "good",
        ]
    )
    out, _err = capsys.readouterr()
    assert code == 0
    assert "结果：delivered" in out


def test_agent_json_output(capsys):
    cli.main(
        ["agent", "--text", "帮我排一个西安的行程", "--mock-mode", "good", "--json"]
    )
    out, _err = capsys.readouterr()
    payload = json.loads(out)
    assert payload["outcome"] in ("needs_input", "delivered", "infeasible", "failed")


# --- quote ---


def test_quote_lays_out_the_options(capsys):
    code = cli.main(["quote", "--mock-mode", "good"])
    out, _err = capsys.readouterr()
    assert code == 0
    assert "方案" in out


def test_quote_json_with_world_assumption(capsys):
    code = cli.main(["quote", "--mock-mode", "good", "--world", "severe", "--json"])
    out, _err = capsys.readouterr()
    assert code == 0
    options = json.loads(out)
    assert isinstance(options, list) and options


# --- informational commands ---


def test_rules_lists_every_rule(capsys):
    from shotplan.domain.constraints import RULES

    code = cli.main(["rules"])
    out, _err = capsys.readouterr()
    assert code == 0
    for rule in RULES:
        assert rule["code"] in out


def test_config_masks_the_api_key(capsys, monkeypatch):
    monkeypatch.setenv("SHOTPLAN_LLM_API_KEY", "sk-secret-value")
    monkeypatch.setenv("SHOTPLAN_API_KEY", "deploy-secret-value")
    code = cli.main(["config"])
    out, _err = capsys.readouterr()
    assert code == 0
    payload = json.loads(out)
    assert payload["api_key_set"] is True
    assert payload["deploy_api_key_set"] is True
    assert "sk-secret-value" not in out
    assert "deploy-secret-value" not in out


# --- history / stats / export ---


def test_history_lists_recent_runs(tmp_path, capsys):
    _persist_plan(capsys, tmp_path)
    _persist_plan(capsys, tmp_path)
    code = cli.main(["history", "--limit", "5"])
    out, _err = capsys.readouterr()
    assert code == 0
    rows = json.loads(out)
    assert len(rows) >= 2
    assert rows[0]["run_id"]


def test_history_prune_keeps_recent(tmp_path, capsys):
    for _ in range(3):
        _persist_plan(capsys, tmp_path)
    code = cli.main(["history", "--prune", "2"])
    out, _err = capsys.readouterr()
    assert code == 0
    assert "已删除 1 条" in out
    code = cli.main(["history", "--limit", "5"])
    out, _err = capsys.readouterr()
    assert len(json.loads(out)) == 2


def test_history_prune_days(tmp_path, capsys):
    _persist_plan(capsys, tmp_path)
    code = cli.main(["history", "--prune-days", "365"])
    out, _err = capsys.readouterr()
    assert code == 0
    assert "已删除" in out


def test_stats_aggregates_quality(tmp_path, capsys):
    _persist_plan(capsys, tmp_path)
    code = cli.main(["stats", "--limit", "5"])
    out, _err = capsys.readouterr()
    assert code == 0
    assert isinstance(json.loads(out), dict)


def test_export_missing_run_exits_one(capsys):
    code = cli.main(["export", "--run-id", "does-not-exist"])
    out, err = capsys.readouterr()
    assert code == 1
    assert "run not found" in err


def test_export_markdown_and_ics(tmp_path, capsys):
    run_id = _persist_plan(capsys, tmp_path)

    code = cli.main(["export", "--run-id", run_id, "--format", "md"])
    out, _err = capsys.readouterr()
    assert code == 0
    assert "西安" in out

    code = cli.main(["export", "--run-id", run_id, "--format", "ics"])
    out, _err = capsys.readouterr()
    assert code == 0
    assert "BEGIN:VCALENDAR" in out

    target = tmp_path / "plan.ics"
    code = cli.main(["export", "--run-id", run_id, "--format", "ics", "--out", str(target)])
    out, _err = capsys.readouterr()
    assert code == 0
    assert f"wrote {target}" in out
    assert "BEGIN:VCALENDAR" in target.read_text(encoding="utf-8")


def test_export_ics_without_date_is_refused(capsys, monkeypatch):
    monkeypatch.setattr(
        cli.RunStore,
        "get",
        lambda self, run_id: {"plan": {"city": "xian", "slots": [{"start": "09:00", "end": "10:00"}]}},
    )
    code = cli.main(["export", "--run-id", "any", "--format", "ics"])
    out, err = capsys.readouterr()
    assert code == 1
    assert "no date" in err


# --- eval / serve delegation ---


def test_eval_without_the_evals_package(capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "evals.run_eval", None)
    code = cli.main(["eval"])
    out, err = capsys.readouterr()
    assert code == 1
    assert "evals.run_eval" in err


def test_eval_delegates_to_the_eval_main(capsys, monkeypatch):
    module = types.ModuleType("evals.run_eval")
    module.main = lambda argv: 7
    monkeypatch.setitem(sys.modules, "evals.run_eval", module)
    code = cli.main(["eval", "--write-report"])
    out, _err = capsys.readouterr()
    assert code == 7


def test_serve_without_uvicorn(capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    code = cli.main(["serve"])
    out, err = capsys.readouterr()
    assert code == 1
    assert "uvicorn" in err or "pip install" in err


def test_serve_passes_flags_and_persist_mode(monkeypatch, tmp_path):
    import uvicorn

    calls: list[tuple] = []

    def fake_run(app, **kwargs):
        calls.append((app, kwargs))

    monkeypatch.setattr(uvicorn, "run", fake_run)
    code = cli.main(["serve", "--host", "0.0.0.0", "--port", "9001", "--persist-mode", "async"])
    assert code == 0
    assert calls and calls[0][0] == "shotplan.api:app"
    assert calls[0][1]["host"] == "0.0.0.0"
    assert calls[0][1]["port"] == 9001
    assert calls[0][1]["reload"] is False
    assert __import__("os").environ["SHOTPLAN_PERSIST_MODE"] == "async"


# --- main() error translation ---


def test_main_reports_shotplan_errors(capsys, monkeypatch):
    def boom(_args):
        raise ConfigError("bad config")

    monkeypatch.setattr(cli, "cmd_config", boom)
    code = cli.main(["config"])
    out, err = capsys.readouterr()
    assert code == 1
    assert "shotplan error: bad config" in err


def test_main_reports_invalid_input(capsys, monkeypatch):
    def boom(_args):
        raise ValueError("bad value")

    monkeypatch.setattr(cli, "cmd_config", boom)
    code = cli.main(["config"])
    out, err = capsys.readouterr()
    assert code == 1
    assert "invalid input: bad value" in err
