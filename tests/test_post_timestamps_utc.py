from datetime import datetime, timezone

from db.serializers import utc_iso


def test_naive_utc_timestamp_gets_z_suffix():
    assert utc_iso(datetime(2026, 11, 25, 9, 46, 8, 225906)) == "2026-11-25T09:46:08.225906Z"


def test_aware_timestamp_is_left_alone():
    value = datetime(2026, 11, 25, 9, 46, tzinfo=timezone.utc)
    assert utc_iso(value) == "2026-11-25T09:46:00+00:00"


def test_none_stays_none():
    assert utc_iso(None) is None
