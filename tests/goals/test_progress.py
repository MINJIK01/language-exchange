from datetime import date

from app.goals.progress import (
    DailyAmount,
    count_numbers,
    count_pending,
    daily_amount,
    merge_ranges,
    next_start,
    percent,
    progress,
)

TODAY = date(2026, 5, 10)


def test_overlap():
    assert merge_ranges([(5, 20), (1, 10)]) == [(1, 20)]
    assert count_numbers([(1, 10), (5, 20)]) == 20


def test_adjacent():
    assert count_numbers([(1, 10), (11, 20)]) == 20


def test_apart():
    assert count_numbers([(1, 5), (10, 12)]) == 8


def test_fully_contained():
    assert count_numbers([(1, 20), (3, 5), (1, 20)]) == 20


def test_pending_overlapping_confirmed():
    assert count_pending([(1, 10)], [(5, 15)]) == 5


def test_pending_fully_confirmed():
    assert count_pending([(1, 10)], [(2, 4)]) == 0


def test_percent_floors_and_caps():
    assert percent(399, 1000) == 39
    assert percent(999, 1000) == 99
    assert percent(1000, 1000) == 100
    assert percent(0, 0) == 0


def test_progress_values():
    p = progress([(1, 124)], [(120, 130)], 1000)
    assert (p.done, p.percent, p.pending) == (124, 12, 6)


def test_daily_amount_rounds_up():
    assert daily_amount(100, date(2026, 5, 25), TODAY) == DailyAmount("per_day", 7)


def test_daily_amount_last_day():
    assert daily_amount(40, TODAY, TODAY) == DailyAmount("per_day", 40)


def test_daily_amount_overdue():
    assert daily_amount(10, date(2026, 5, 9), TODAY).status == "overdue"


def test_daily_amount_none_remaining():
    assert daily_amount(0, date(2026, 5, 9), TODAY).status == "none"


def test_next_start():
    assert next_start([]) == 1
    assert next_start([10, 148, 30]) == 149
