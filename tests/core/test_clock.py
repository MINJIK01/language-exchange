from datetime import UTC, date, datetime, timedelta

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
    c = FixedClock(
        datetime(2026, 11, 2, 16, 30, tzinfo=UTC)
    )  # Seoul 11-03 01:30, London 11-02 16:30
    assert local_today(c, "Asia/Seoul") == date(2026, 11, 3)
    assert local_today(c, "Europe/London") == date(2026, 11, 2)
