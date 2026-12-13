"""Structural validation of knowledge files: wrong shapes must be KnowledgeError.

The type-level tests in test_knowledge_loader_types.py cover bad values inside
an otherwise valid structure. This file covers the structure itself: a missing
file, invalid JSON, a non-object top level, empty collections, non-dict items,
missing required fields, and duplicate ids.
"""

from __future__ import annotations

import json

import pytest

from shotplan.domain.errors import KnowledgeError
from shotplan.knowledge import loader


def _clear():
    loader.load_locations.cache_clear()
    loader.load_styles.cache_clear()
    loader.knowledge_version.cache_clear()


def _write(tmp_path, content, name="locations.json"):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


# --- _read_json: file-level errors ---


def test_missing_file_raises(tmp_path):
    with pytest.raises(KnowledgeError, match="missing"):
        loader.load_locations(tmp_path / "nope.json")


def test_invalid_json_raises(tmp_path):
    path = _write(tmp_path, "{not json")
    with pytest.raises(KnowledgeError, match="invalid JSON"):
        loader.load_locations(path)


def test_top_level_list_raises(tmp_path):
    path = _write(tmp_path, json.dumps([1, 2, 3]))
    with pytest.raises(KnowledgeError, match="top level"):
        loader.load_locations(path)


# --- load_locations: structural errors ---


def test_empty_cities_raises(tmp_path):
    path = _write(tmp_path, json.dumps({"cities": {}}))
    with pytest.raises(KnowledgeError, match="non-empty 'cities'"):
        loader.load_locations(path)


def test_cities_not_dict_raises(tmp_path):
    path = _write(tmp_path, json.dumps({"cities": [1, 2]}))
    with pytest.raises(KnowledgeError, match="'cities' object"):
        loader.load_locations(path)


def test_city_not_dict_raises(tmp_path):
    path = _write(tmp_path, json.dumps({"cities": {"x": "not a dict"}}))
    with pytest.raises(KnowledgeError, match="must be an object"):
        loader.load_locations(path)


def test_city_no_locations_raises(tmp_path):
    path = _write(tmp_path, json.dumps({"cities": {"x": {"name": "X"}}}))
    with pytest.raises(KnowledgeError, match="no locations"):
        loader.load_locations(path)


def test_location_not_dict_raises(tmp_path):
    path = _write(tmp_path, json.dumps({"cities": {"x": {"name": "X", "locations": ["bad"]}}}))
    with pytest.raises(KnowledgeError, match="must be an object"):
        loader.load_locations(path)


def test_location_missing_fields_raises(tmp_path):
    item = {"id": "spot", "source": "t", "last_verified_at": "2026-01-01"}
    path = _write(tmp_path, json.dumps({"cities": {"x": {"name": "X", "locations": [item]}}}))
    with pytest.raises(KnowledgeError, match="missing fields"):
        loader.load_locations(path)


def test_duplicate_location_id_raises(tmp_path):
    item = {
        "id": "spot", "source": "t", "last_verified_at": "2026-01-01",
        "name": "S", "district": "x", "tags": ["t"],
        "best_light": ["golden"], "indoor": False, "min_minutes": 60,
        "travel_min_from_center": 10, "cost_cny": 0, "crowd": "low", "notes": "",
    }
    path = _write(tmp_path, json.dumps({"cities": {"x": {"name": "X", "locations": [item, item]}}}))
    with pytest.raises(KnowledgeError, match="duplicate"):
        loader.load_locations(path)


def test_tags_not_list_of_strings_raises(tmp_path):
    item = {
        "id": "spot", "source": "t", "last_verified_at": "2026-01-01",
        "name": "S", "district": "x", "tags": "tang",
        "best_light": ["golden"], "indoor": False, "min_minutes": 60,
        "travel_min_from_center": 10, "cost_cny": 0, "crowd": "low", "notes": "",
    }
    path = _write(tmp_path, json.dumps({"cities": {"x": {"name": "X", "locations": [item]}}}))
    with pytest.raises(KnowledgeError, match="list of strings"):
        loader.load_locations(path)


def test_indoor_not_bool_raises(tmp_path):
    item = {
        "id": "spot", "source": "t", "last_verified_at": "2026-01-01",
        "name": "S", "district": "x", "tags": ["t"],
        "best_light": ["golden"], "indoor": "yes", "min_minutes": 60,
        "travel_min_from_center": 10, "cost_cny": 0, "crowd": "low", "notes": "",
    }
    path = _write(tmp_path, json.dumps({"cities": {"x": {"name": "X", "locations": [item]}}}))
    with pytest.raises(KnowledgeError, match="must be a boolean"):
        loader.load_locations(path)


def test_latitude_not_number_raises(tmp_path):
    item = {
        "id": "spot", "source": "t", "last_verified_at": "2026-01-01",
        "name": "S", "district": "x", "tags": ["t"],
        "best_light": ["golden"], "indoor": False, "min_minutes": 60,
        "travel_min_from_center": 10, "cost_cny": 0, "crowd": "low", "notes": "",
        "latitude": "34.26",
    }
    path = _write(tmp_path, json.dumps({"cities": {"x": {"name": "X", "locations": [item]}}}))
    with pytest.raises(KnowledgeError, match="must be a number"):
        loader.load_locations(path)


# --- load_styles: structural errors ---


def test_empty_styles_raises(tmp_path):
    path = _write(tmp_path, json.dumps({"styles": []}), name="styles.json")
    with pytest.raises(KnowledgeError, match="non-empty 'styles'"):
        loader.load_styles(path)


def test_styles_not_list_raises(tmp_path):
    path = _write(tmp_path, json.dumps({"styles": {}}), name="styles.json")
    with pytest.raises(KnowledgeError, match="'styles' list"):
        loader.load_styles(path)


def test_style_missing_fields_raises(tmp_path):
    item = {"id": "s", "source": "t", "last_verified_at": "2026-01-01"}
    path = _write(tmp_path, json.dumps({"styles": [item]}), name="styles.json")
    with pytest.raises(KnowledgeError, match="missing fields"):
        loader.load_styles(path)


def test_duplicate_style_id_raises(tmp_path):
    item = {
        "id": "s", "source": "t", "last_verified_at": "2026-01-01",
        "name": "S", "era": "tang", "makeup_minutes": 30,
        "costume_minutes": 30, "price_cny": [100, 200],
        "suitable_tags": ["tang"], "avoid_tags": [], "notes": "",
    }
    path = _write(tmp_path, json.dumps({"styles": [item, item]}), name="styles.json")
    with pytest.raises(KnowledgeError, match="duplicate"):
        loader.load_styles(path)


# --- knowledge_version: OSError path ---


def test_knowledge_version_missing_file_raises(monkeypatch, tmp_path):
    """knowledge_version must not leak a raw FileNotFoundError."""
    import shotplan.knowledge.loader as mod

    original = mod.DATA_DIR
    monkeypatch.setattr(mod, "DATA_DIR", tmp_path)
    _clear()
    with pytest.raises(KnowledgeError, match="cannot read"):
        loader.knowledge_version()
    _clear()
    monkeypatch.setattr(mod, "DATA_DIR", original)
    _clear()
