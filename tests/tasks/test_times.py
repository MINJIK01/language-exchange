from app.tasks.times import local_date, local_time

UTC_VALUE = "2026-01-01T16:00:00+00:00"


def test_seoul_moves_to_next_day():
    assert local_time(UTC_VALUE, "Asia/Seoul") == "2026-01-02 01:00"
    assert local_date(UTC_VALUE, "Asia/Seoul") == "2026-01-02"


def test_utc_keeps_date():
    assert local_time(UTC_VALUE, "UTC") == "2026-01-01 16:00"
    assert local_date(UTC_VALUE, "UTC") == "2026-01-01"


def test_los_angeles_same_day_when_afternoon_in_utc():
    assert local_time(UTC_VALUE, "America/Los_Angeles") == "2026-01-01 08:00"
    assert local_date(UTC_VALUE, "America/Los_Angeles") == "2026-01-01"


def test_los_angeles_goes_back_one_day():
    value = "2026-01-01T03:00:00+00:00"
    assert local_time(value, "America/Los_Angeles") == "2025-12-31 19:00"
    assert local_date(value, "America/Los_Angeles") == "2025-12-31"
