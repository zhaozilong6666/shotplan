"""Smoke the public demo without spending model money.

The Render demo is a real deployment of the same app, pinned to mock. This
script checks the pieces a browser would need: health, HTML, catalog, a plan
with the expected headers, and that the plan actually passes the validator.
It is intentionally small: the public instance has a 30 req/min limit.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any

import httpx

PLAN = {
    "city": "xian",
    "date": "2026-10-04",
    "hours": 6,
    "budget_cny": 1500,
    "styles": ["tang"],
    "preferences": [],
}


def _check(name: str, ok: bool, detail: str) -> bool:
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    return ok


def run(base_url: str, requests: int) -> int:
    ok = True
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=120, trust_env=False) as client:
        started = time.perf_counter()
        health = client.get("/api/health")
        ok &= _check(
            "health",
            health.status_code == 200 and health.json().get("provider") == "mock",
            f"{health.status_code} {health.text[:120]} ({time.perf_counter() - started:.1f}s)",
        )

        home = client.get("/")
        ok &= _check("home", home.status_code == 200 and "shotplan" in home.text, str(home.status_code))

        catalog = client.get("/api/catalog")
        cities = (catalog.json().get("cities") or []) if catalog.status_code == 200 else []
        ok &= _check("catalog", bool(cities), f"{len(cities)} cities")

        first = client.post("/api/plan", json=PLAN)
        body: dict[str, Any] = first.json() if first.status_code == 200 else {}
        validation = body.get("validation") or {}
        slots = (body.get("plan") or {}).get("slots") or []
        headers = {key.lower(): value for key, value in first.headers.items()}
        ok &= _check(
            "plan",
            first.status_code == 200
            and body.get("status") == "ok"
            and validation.get("hard_pass") is True
            and len(slots) > 0,
            f"status={body.get('status')} hard_pass={validation.get('hard_pass')} slots={len(slots)}",
        )
        ok &= _check(
            "timing headers",
            "x-pipeline-duration-ms" in headers and "x-persist-duration-ms" in headers,
            ", ".join(sorted(k for k in headers if k.startswith("x-"))[:4]),
        )

        for index in range(1, requests):
            started = time.perf_counter()
            response = client.post("/api/plan", json=PLAN)
            latency = (time.perf_counter() - started) * 1000
            good = response.status_code == 200 and response.json().get("status") == "ok"
            ok &= _check(f"repeat {index}", good, f"{latency:.0f}ms")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--base-url",
        default=os.environ.get("SHOTPLAN_DEMO_URL", "https://shotplan-demo-lydp.onrender.com"),
    )
    parser.add_argument("--requests", type=int, default=2, help="1-5; public limit is 30/min")
    args = parser.parse_args(argv)
    if not 1 <= args.requests <= 5:
        print("--requests must be 1..5", file=sys.stderr)
        return 2
    return run(args.base_url, args.requests)


if __name__ == "__main__":
    raise SystemExit(main())
