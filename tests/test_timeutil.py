from datetime import datetime, timedelta, timezone

import pytest

from newsintel.timeutil import parse_utc_iso, to_utc_iso


def test_converts_to_utc():
    rome = timezone(timedelta(hours=1))
    assert to_utc_iso(datetime(2026, 1, 2, 15, 30, tzinfo=rome)) == "2026-01-02T14:30:00Z"


def test_naive_rejected():
    with pytest.raises(ValueError):
        to_utc_iso(datetime(2026, 1, 2))


def test_parse_roundtrip():
    assert to_utc_iso(parse_utc_iso("2026-01-02T14:30:00Z")) == "2026-01-02T14:30:00Z"
    with pytest.raises(ValueError):
        parse_utc_iso("2026-01-02 14:30")
