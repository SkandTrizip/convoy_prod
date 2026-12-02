"""Unit tests for the map-pin helpers in services/spatial.py (no DB, no network).

Run from the repo root: .venv/bin/python -m pytest tests/test_search_map_pins.py
"""

from services.spatial import _build_ranked_matches, _pin_position


def test_pin_uses_current_location_when_valid():
    assert _pin_position({"lat": 28.6, "lng": 77.2}, {"lat": 19.0, "lng": 72.8}) == (28.6, 77.2)


def test_pin_falls_back_to_origin_when_current_location_missing_or_malformed():
    origin = {"lat": 19.0, "lng": 72.8}
    assert _pin_position(None, origin) == (19.0, 72.8)
    assert _pin_position({"lat": "x", "lng": 77.2}, origin) == (19.0, 72.8)
    assert _pin_position({"lat": 95, "lng": 77.2}, origin) == (19.0, 72.8)


def test_pin_is_none_when_no_usable_position():
    assert _pin_position(None, None) is None
    assert _pin_position({}, {"lat": True, "lng": 1}) is None


def test_ranked_matches_shared_by_list_and_map_requires_a_side():
    import pytest

    with pytest.raises(ValueError):
        _build_ranked_matches(None, None, None, None, None, None, False, False, 150, None, None, None)
    sql, params, rank_expr, has_origin, has_destination = _build_ranked_matches(
        28.6, 77.2, None, None, "Delhi", None, False, False, 150, "Open Body", 10, None
    )
    assert has_origin and not has_destination
    assert rank_expr == "origin_distance_km"
    assert params["truck_type"] == "Open Body" and params["min_capacity"] == 10
    assert "offset" not in params
