"""Build the static interactive demo from the real offline pipeline.

The demo is intentionally backend-free: every scenario is generated once, here,
by the same code path the API uses, then embedded into `demo/data.js`. That keeps
the published page honest about being a snapshot while still exercising the real
validator instead of hand-written sample JSON.

Usage:
    python scripts/build_demo.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

os.environ["SHOTPLAN_PROVIDER"] = "mock"
os.environ["SHOTPLAN_DB_PATH"] = str(
    Path(tempfile.gettempdir()) / "shotplan-demo-build.db"
)

from fastapi.testclient import TestClient  # noqa: E402

from shotplan.api import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo" / "data.js"

BASE = {
    "city": "xian",
    "date": "2026-10-04",
    "party_size": 1,
}

SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "standard",
        "label": "标准需求",
        "brief": "10 月 4 日去西安拍唐制，6 小时，预算 1500 元，想要傍晚光线，1 个人。",
        "body": {
            **BASE,
            "hours": 6,
            "budget_cny": 1500,
            "styles": ["tang"],
            "preferences": ["傍晚光线"],
            "avoid": [],
        },
    },
    {
        "id": "tight-time",
        "label": "只有 3 小时",
        "brief": "西安宋制，只有 3 小时，预算 1500 元。",
        "body": {
            **BASE,
            "hours": 3,
            "budget_cny": 1500,
            "styles": ["song"],
            "preferences": ["时间紧"],
            "avoid": [],
        },
    },
    {
        "id": "tight-budget",
        "label": "预算 800 元",
        "brief": "西安民国旗装，6 小时，预算只有 800 元。",
        "body": {
            **BASE,
            "hours": 6,
            "budget_cny": 800,
            "styles": ["republic"],
            "preferences": ["控制预算"],
            "avoid": [],
        },
    },
    {
        "id": "avoid",
        "label": "排除热门景点",
        "brief": "西安唐制，6 小时，预算 1500 元；避开大唐芙蓉园和大雁塔，想要人少。",
        "body": {
            **BASE,
            "hours": 6,
            "budget_cny": 1500,
            "styles": ["tang"],
            "preferences": ["人少"],
            "avoid": ["datang_furong_garden", "big_wild_goose_pagoda"],
        },
    },
    {
        "id": "infeasible",
        "label": "预算不足（会拒绝）",
        "brief": "预算 200 元，只有 1.5 小时，西安唐制。",
        "body": {
            **BASE,
            "hours": 1.5,
            "budget_cny": 200,
            "styles": ["tang"],
            "preferences": [],
            "avoid": [],
        },
        "providers": ["good"],
    },
]


def _fragility_summary(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """Summary only: the per-slot witness list triples the size of data.js."""
    if not raw:
        return None
    keep = (
        "radius_minutes", "spare_minutes", "radius_cny", "radius_ratio",
        "zero_slack_count", "verified", "hard_pass", "weakest",
    )
    return {key: raw.get(key) for key in keep}


def _faults_summary(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """Same reasoning as the radius: the demo needs the verdict, not the evidence."""
    if not raw:
        return None
    return {
        "hard_pass": raw.get("hard_pass"),
        "single_point_count": raw.get("single_point_count"),
        "same_match_count": raw.get("same_match_count"),
        "weak_match_count": raw.get("weak_match_count"),
        "points": [
            {
                "location_id": point.get("location_id"),
                "substitute": point.get("substitute"),
                "match": point.get("match"),
                "extra_cost_cny": point.get("extra_cost_cny"),
                "shift_minutes": point.get("shift_minutes"),
                "reason": point.get("reason"),
                "single_point": point.get("single_point"),
            }
            for point in (raw.get("points") or [])
        ],
    }


def _recovery_summary(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """Summary plus the worst point: the per-slot list belongs in the CLI."""
    if not raw:
        return None
    return {
        "hard_pass": raw.get("hard_pass"),
        "radius": raw.get("radius"),
        "repairable_radius": raw.get("repairable_radius"),
        "improved_count": raw.get("improved_count"),
        "gain_median": raw.get("gain_median"),
        "point_count": len(raw.get("points") or []),
        "worst": raw.get("worst"),
    }


def _booking_summary(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    return {
        "current_hours": raw.get("current_hours"),
        "max_target": raw.get("max_target"),
        "points": raw.get("points") or [],
    }


def _simulation_summary(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    keep = ("trials", "p_delivered", "p_any", "delivered", "repaired", "degraded", "failed", "assumptions")
    return {key: raw.get(key) for key in keep}


def snapshot(data: dict[str, Any]) -> dict[str, Any]:
    plan = data.get("plan") or {}
    validation = data.get("validation") or {}
    request = dict(data.get("request") or {})
    # request_id is regenerated on every run; it would make the demo data
    # differ from itself and turn the build into a permanent diff.
    request.pop("request_id", None)
    return {
        "status": data.get("status"),
        "provider": (data.get("trace") or {}).get("provider"),
        "request": request,
        "score": validation.get("score"),
        "hard_pass": validation.get("hard_pass"),
        "issues": validation.get("issues") or [],
        "plan": {
            "city": plan.get("city"),
            "date": plan.get("date"),
            "slots": plan.get("slots") or [],
            "styling": plan.get("styling") or {},
            "total_cost_cny": plan.get("total_cost_cny"),
            "alternatives": plan.get("alternatives") or [],
            "assumptions": plan.get("assumptions") or [],
            "source_refs": plan.get("source_refs") or [],
        },
        "feasibility": data.get("feasibility"),
        # Certified headroom (robustness.py). Kept in the demo because "how long
        # can it slip before it breaks" is the question the static page could
        # not answer at all, and the number is verified by the same validator.
        "fragility": _fragility_summary(data.get("fragility")),
        "faults": _faults_summary(data.get("faults")),
        "recovery": _recovery_summary(data.get("recovery")),
        "booking": _booking_summary(data.get("booking")),
        "simulation": _simulation_summary(data.get("simulation")),
    }


def main(argv: list[str] | None = None) -> int:

    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if demo/data.js is stale")
    parser.add_argument("--write", action="store_true", help="write demo/data.js (the default)")
    args = parser.parse_args(argv)
    scenarios: dict[str, Any] = {}
    with TestClient(app) as client:
        for scenario in SCENARIOS:
            runs: dict[str, Any] = {}
            for provider in scenario.get("providers", ["good", "naive"]):
                body = {**scenario["body"], "mock_mode": provider}
                response = client.post("/api/plan", json=body)
                if response.status_code != 200:
                    raise SystemExit(
                        f"{scenario['id']}/{provider}: HTTP {response.status_code} "
                        f"{response.text[:300]}"
                    )
                runs[provider] = snapshot(response.json())
            scenarios[scenario["id"]] = {
                "label": scenario["label"],
                "brief": scenario["brief"],
                "runs": runs,
            }

    payload = {
        "generated_by": "scripts/build_demo.py",
        "model": "mock",
        "date": BASE["date"],
        "scenarios": scenarios,
    }
    rendered = (
        "window.SHOTPLAN_DEMO = "
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + ";\n"
    )
    if args.check:
        existing = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if existing != rendered:
            print(f"demo data is stale: {OUT}; run python scripts/build_demo.py --write", file=sys.stderr)
            return 1
        print("demo data is current")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(rendered, encoding="utf-8", newline="\n")
    total = sum(len(run["plan"]["slots"]) for item in scenarios.values() for run in item["runs"].values())
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.1f} KB, {total} slots)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
