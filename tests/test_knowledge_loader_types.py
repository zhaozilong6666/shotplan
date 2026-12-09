"""Malformed knowledge types must be KnowledgeError, not a leaking TypeError."""

from __future__ import annotations

import json

import pytest

from shotplan.domain.errors import KnowledgeError
from shotplan.knowledge import loader


def _location(**overrides):
    item = {
        "id": "spot", "source": "test", "last_verified_at": "2026-01-01",
        "name": "Spot", "district": "x", "tags": ["tang"],
        "best_light": ["golden"], "indoor": False, "min_minutes": 60,
        "travel_min_from_center": 10, "cost_cny": 0, "crowd": "low",
        "notes": "",
    }
    item.update(overrides)
    return item


def _style(**overrides):
    item = {
        "id": "s", "source": "test", "last_verified_at": "2026-01-01",
        "name": "Style", "era": "tang", "makeup_minutes": 30,
        "costume_minutes": 30, "price_cny": [100, 200],
        "suitable_tags": ["tang"], "avoid_tags": [], "notes": "",
    }
    item.update(overrides)
    return item


def _write(tmp_path, *, location=None, style=None):
    (tmp_path / "locations.json").write_text(
        json.dumps({"cities": {"x": {"name": "X", "locations": [location or _location()]}}}),
        encoding="utf-8",
    )
    (tmp_path / "styles.json").write_text(
        json.dumps({"styles": [style or _style()]}), encoding="utf-8"
    )


def _fresh_loader(tmp_path):
    loader.load_locations.cache_clear()
    loader.load_styles.cache_clear()
    return tmp_path / "locations.json", tmp_path / "styles.json"


@pytest.mark.parametrize("field,bad", [
    ("min_minutes", "10"),
    ("min_minutes", True),
    ("travel_min_from_center", "x"),
    ("cost_cny", "0"),
    ("cost_cny", -1),
])
def test_location_numeric_types_rejected(tmp_path, field, bad):
    _write(tmp_path, location=_location(**{field: bad}))
    loc_path, _ = _fresh_loader(tmp_path)
    with pytest.raises(KnowledgeError, match="invalid numbers"):
        loader.load_locations(loc_path)
    loader.load_locations.cache_clear()


@pytest.mark.parametrize("field,bad", [
    ("makeup_minutes", -1),
    ("costume_minutes", "x"),
    ("price_cny", ["a", "b"]),
    ("price_cny", [-10, 20]),
])
def test_style_numeric_types_rejected(tmp_path, field, bad):
    _write(tmp_path, style=_style(**{field: bad}))
    _, style_path = _fresh_loader(tmp_path)
    with pytest.raises(KnowledgeError, match="invalid (price_cny|minutes)"):
        loader.load_styles(style_path)
    loader.load_styles.cache_clear()


def test_valid_knowledge_still_loads(tmp_path):
    _write(tmp_path)
    loc_path, style_path = _fresh_loader(tmp_path)
    assert "x" in loader.load_locations(loc_path)["cities"]
    assert loader.load_styles(style_path)["styles"][0]["id"] == "s"
    loader.load_locations.cache_clear()
    loader.load_styles.cache_clear()
