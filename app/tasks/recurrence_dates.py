"""Pure date and amount arithmetic for repeating tasks (no database, no clock)."""

from datetime import date, timedelta

WINDOW_DAYS_AHEAD = 6
WINDOW_DAYS_BACK = 30


def parse_weekdays(raw: str) -> frozenset[int]:
    """'0,2,4' to {0, 2, 4}, Monday being 0."""
    return frozenset(int(part) for part in raw.split(",") if part.strip())


def weekdays_text(days: frozenset[int] | set[int]) -> str:
    return ",".join(str(d) for d in sorted(days))


def sorted_weekdays(days: frozenset[int] | set[int]) -> list[int]:
    """Monday-first order, for a label such as 'every Mon, Wed, Fri'."""
    return sorted(days)


def occurrence_dates(
    weekdays: frozenset[int] | set[int],
    start: date,
    end: date | None,
    lo: date,
    hi: date,
) -> list[date]:
    """Repeat dates within [lo, hi], also clipped to [start, end] (end may be None)."""
    first = max(lo, start)
    last = hi if end is None else min(hi, end)
    out = []
    day = first
    while day <= last:
        if day.weekday() in weekdays:
            out.append(day)
        day += timedelta(days=1)
    return out


def creation_window(today: date, last_opened: date | None) -> tuple[date, date]:
    """Dates to create: today..today+6, reaching back (at most 30 days) to the last visit."""
    start = today
    if last_opened is not None:
        start = min(today, max(today - timedelta(days=WINDOW_DAYS_BACK), last_opened))
    return start, today + timedelta(days=WINDOW_DAYS_AHEAD)


def per_amount(remaining_numbers: int, remaining_dates: int) -> int:
    """Amount for each date: remaining numbers divided by remaining dates, rounded up."""
    if remaining_numbers <= 0 or remaining_dates <= 0:
        return 0
    return -(-remaining_numbers // remaining_dates)


def next_range(next_start: int, amount: int, total: int) -> tuple[int, int, bool] | None:
    """(start, end, finished) for the next date; the last one takes what is left.

    None when nothing is left or the amount is not positive.
    """
    if amount <= 0 or next_start > total:
        return None
    end = min(next_start + amount - 1, total)
    return next_start, end, end >= total


def amount_for(
    remaining_numbers: int,
    weekdays: frozenset[int] | set[int],
    start: date,
    end: date | None,
    target: date,
) -> int:
    """Amount per repeat date from `start` to the target date, or to `end` when it is earlier.

    The script in static/repeat_amount.js does the same arithmetic.
    """
    last = target if end is None else min(end, target)
    dates = occurrence_dates(weekdays, start, last, start, last)
    return per_amount(remaining_numbers, len(dates))
