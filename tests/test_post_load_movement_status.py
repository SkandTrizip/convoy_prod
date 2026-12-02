"""Unit tests for the Empty/Loaded + Idle/Running status of truck posts (no DB, no network).

Run from the repo root: .venv/bin/python -m pytest tests/test_post_load_movement_status.py
"""

import uuid
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from db.base import TruckRoute
from db.serializers import truck_route_to_dict
from models import CreateTruckPostRequest, EditTruckPostRequest

LOC = {"lat": 28.6, "lng": 77.2, "name": "Delhi", "type": "city"}


def _create(**extra):
    return CreateTruckPostRequest(
        vehicleId=str(uuid.uuid4()), origin=LOC, destinations=[LOC], currentLocation=LOC, **extra
    )


def _route(**extra) -> TruckRoute:
    now = datetime.utcnow()
    return TruckRoute(
        id=uuid.uuid4(), truck_id=uuid.uuid4(), user_id=uuid.uuid4(), truck_number="DL1AB1234",
        truck_type="Open Body", capacity=10, origin_name="Delhi", origin={**LOC},
        current_location={**LOC}, status="available", created_at=now,
        expires_at=now + timedelta(hours=24), **extra,
    )


def test_create_accepts_valid_statuses():
    req = _create(loadStatus="loaded", movementStatus="idle")
    assert (req.loadStatus, req.movementStatus) == ("loaded", "idle")


def test_old_app_versions_can_still_post_without_statuses():
    req = _create()
    assert req.loadStatus is None and req.movementStatus is None


@pytest.mark.parametrize("field,value", [("loadStatus", "full"), ("movementStatus", "moving"), ("loadStatus", "")])
def test_invalid_values_are_rejected(field, value):
    with pytest.raises(ValidationError):
        _create(**{field: value})
    with pytest.raises(ValidationError):
        EditTruckPostRequest(**{field: value})


def test_edit_statuses_are_optional():
    assert EditTruckPostRequest().loadStatus is None
    assert EditTruckPostRequest(movementStatus="running").movementStatus == "running"


def test_serializer_exposes_statuses():
    d = truck_route_to_dict(_route(load_status="empty", movement_status="running"), [])
    assert (d["loadStatus"], d["movementStatus"]) == ("empty", "running")


def test_existing_posts_without_statuses_serialize_as_null():
    d = truck_route_to_dict(_route(), [])
    assert d["loadStatus"] is None and d["movementStatus"] is None
    assert d["truckNumber"] == "DL1AB1234"  # nothing else changed
