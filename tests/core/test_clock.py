from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfoNotFoundError

import pytest

from app.core.clock import FixedClock, SystemClock, local_today


def test_fixed_clock_returns_and_advances():
    c = FixedClock(datetime(2026, 11, 2, 15, 0, tzinfo=UTC))
    c.advance(timedelta(hours=10))
    assert c.now() == datetime(2026, 11, 3, 1, 0, tzinfo=UTC)


def test_fixed_clock_rejects_naive_datetime():
    with pytest.raises(ValueError):
        FixedClock(datetime(2026, 11, 2))


def test_system_clock_is_utc_aware():
    assert SystemClock().now().utcoffset() == timedelta(0)


def test_local_today_depends_on_timezone():
    # Seoul is 11-03 01:30, London is 11-02 16:30
    c = FixedClock(datetime(2026, 11, 2, 16, 30, tzinfo=UTC))
    assert local_today(c, "Asia/Seoul") == date(2026, 11, 3)
    assert local_today(c, "Europe/London") == date(2026, 11, 2)


def test_local_today_unknown_timezone_raises():
    c = FixedClock(datetime(2026, 11, 2, 16, 30, tzinfo=UTC))
    with pytest.raises(ZoneInfoNotFoundError):
        local_today(c, "Mars/Base")


def test_local_today_around_utc_midnight():
    # Seoul is UTC+9, so it is already 11-03 at both instants
    before = FixedClock(datetime(2026, 11, 2, 23, 59, tzinfo=UTC))
    assert local_today(before, "UTC") == date(2026, 11, 2)
    assert local_today(before, "Asia/Seoul") == date(2026, 11, 3)

    after = FixedClock(datetime(2026, 11, 3, 0, 0, tzinfo=UTC))
    assert local_today(after, "UTC") == date(2026, 11, 3)
    assert local_today(after, "Asia/Seoul") == date(2026, 11, 3)
