from datetime import date

import pytest

from app.tasks.recurrence_dates import (
    creation_window,
    next_range,
    occurrence_dates,
    parse_weekdays,
    per_amount,
    sorted_weekdays,
)

MWF = parse_weekdays("4,0,2")


def test_weekdays_sorted():
    assert sorted_weekdays(MWF) == [0, 2, 4]


def test_dates_in_range():
    got = occurrence_dates(MWF, date(2026, 1, 1), None, date(2026, 3, 2), date(2026, 3, 8))
    assert got == [date(2026, 3, 2), date(2026, 3, 4), date(2026, 3, 6)]


def test_before_start_skipped():
    got = occurrence_dates(MWF, date(2026, 3, 4), None, date(2026, 3, 2), date(2026, 3, 8))
    assert got == [date(2026, 3, 4), date(2026, 3, 6)]
    assert occurrence_dates(MWF, date(2026, 3, 9), None, date(2026, 3, 2), date(2026, 3, 8)) == []


def test_end_day_included_next_day_not():
    args = (MWF, date(2026, 1, 1))
    assert occurrence_dates(*args, date(2026, 3, 6), date(2026, 3, 2), date(2026, 3, 8))[
        -1
    ] == date(2026, 3, 6)
    got = occurrence_dates(*args, date(2026, 3, 5), date(2026, 3, 2), date(2026, 3, 8))
    assert got == [date(2026, 3, 2), date(2026, 3, 4)]


def test_year_boundary():
    got = occurrence_dates(MWF, date(2026, 1, 1), None, date(2026, 12, 28), date(2027, 1, 3))
    assert got == [date(2026, 12, 28), date(2026, 12, 30), date(2027, 1, 1)]


def test_window_default_and_long_absence():
    today = date(2026, 3, 31)
    assert creation_window(today, None) == (today, date(2026, 4, 6))
    assert creation_window(today, today) == (today, date(2026, 4, 6))
    assert creation_window(today, date(2026, 3, 25))[0] == date(2026, 3, 25)
    assert creation_window(today, date(2026, 2, 28))[0] == date(2026, 3, 1)
    assert creation_window(today, date(2025, 1, 1))[0] == date(2026, 3, 1)


def test_per_amount_rounds_up():
    assert per_amount(10, 3) == 4
    assert per_amount(9, 3) == 3
    assert per_amount(0, 3) == 0


def test_next_range_last_takes_remainder_and_finishes():
    assert next_range(1, 4, 10) == (1, 4, False)
    assert next_range(9, 4, 10) == (9, 10, True)
    assert next_range(7, 4, 10) == (7, 10, True)
    assert next_range(11, 4, 10) is None


def test_occurrence_unique(db, fixed_clock):
    db.execute(
        "INSERT INTO users (name, name_key, password_hash, created_at, password_changed_at)"
        " VALUES ('가온', '가온', 'x', 'x', 'x')",
        (),
    )
    uid = db.execute("SELECT id FROM users", ()).rows[0]["id"]
    sid = db.execute(
        "INSERT INTO subjects (created_by, name, kind, created_at)"
        " VALUES (?, 's', 'learn', 'x') RETURNING id",
        (uid,),
    ).rows[0]["id"]
    rid = db.execute(
        "INSERT INTO task_recurrences"
        " (subject_id, created_by, title, weekdays, start_date, created_at)"
        " VALUES (?, ?, 't', '0', '2026-01-05', 'x') RETURNING id",
        (sid, uid),
    ).rows[0]["id"]
    sql = "INSERT INTO recurrence_occurrences (recurrence_id, occ_date) VALUES (?, '2026-01-05')"
    db.execute(sql, (rid,))
    with pytest.raises(Exception, match="UNIQUE"):
        db.execute(sql, (rid,))
