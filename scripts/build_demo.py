"""Build the static interactive demo from the real offline pipeline.

The demo is intentionally backend-free: every scenario is generated once, here,
by the same code path the API uses, then embedded into `demo/data.js`. That keeps
the published page honest about being a snapshot while still exercising the real
validator instead of hand-written sample JSON.

Usage:
    python scripts/build_demo.py
"""

from __future__ import annotations

import json
import os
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


def snapshot(data: dict[str, Any]) -> dict[str, Any]:
    plan = data.get("plan") or {}
    validation = data.get("validation") or {}
    return {
        "status": data.get("status"),
        "provider": (data.get("trace") or {}).get("provider"),
        "request": data.get("request") or {},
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
    }


def main() -> int:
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
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "window.SHOTPLAN_DEMO = "
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + ";\n",
        encoding="utf-8",
    )
    total = sum(len(run["plan"]["slots"]) for item in scenarios.values() for run in item["runs"].values())
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.1f} KB, {total} slots)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
