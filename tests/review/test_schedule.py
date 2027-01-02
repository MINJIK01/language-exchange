from datetime import UTC, date, datetime

import pytest

from app.core.clock import FixedClock, local_today
from app.review.schedule import INTERVALS, next_interval_days, next_review, next_stage

TODAY = date(2026, 11, 2)


def test_new_card_known_is_one_day():
    assert next_review(None, True, TODAY) == (0, date(2026, 11, 3))
    assert next_interval_days(None) == 1


@pytest.mark.parametrize("stage", range(len(INTERVALS) - 1))
def test_known_moves_up_each_stage(stage):
    new_stage, due = next_review(stage, True, TODAY)
    assert new_stage == stage + 1
    assert (due - TODAY).days == INTERVALS[stage + 1]
    assert next_interval_days(stage) == INTERVALS[stage + 1]


def test_intervals():
    assert INTERVALS == (1, 3, 7, 14, 30, 60)


def test_after_sixty_stays_sixty():
    last = len(INTERVALS) - 1
    assert next_stage(last, True) == last
    assert next_review(last, True, TODAY) == (last, date(2027, 1, 1))
    assert next_interval_days(last) == 60


@pytest.mark.parametrize("stage", [None, 0, 1, 3, 5])
def test_forgot_goes_back_to_first_stage_tomorrow(stage):
    assert next_review(stage, False, TODAY) == (0, date(2026, 11, 3))
    assert next_interval_days(stage, False) == 1


def test_two_timezones_have_different_today():
    clock = FixedClock(datetime(2026, 11, 2, 20, 0, tzinfo=UTC))
    seoul = local_today(clock, "Asia/Seoul")
    la = local_today(clock, "America/Los_Angeles")
    assert (seoul, la) == (date(2026, 11, 3), date(2026, 11, 2))
    assert next_review(2, True, seoul)[1] == date(2026, 11, 17)
    assert next_review(2, True, la)[1] == date(2026, 11, 16)


def test_after_days_off_counts_from_today():
    # due 2026-10-01 but reviewed on 2026-11-02: the schedule starts from today
    assert next_review(2, True, TODAY) == (3, date(2026, 11, 16))
    assert next_review(2, False, TODAY) == (0, date(2026, 11, 3))


def test_negative_stage_is_clamped_to_first_stage():
    assert next_stage(-3, True) == 0
