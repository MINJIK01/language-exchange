from datetime import date, timedelta

INTERVALS = (1, 3, 7, 14, 30, 60)
FIRST_STAGE = 0
LAST_STAGE = len(INTERVALS) - 1


def next_stage(stage: int | None, known: bool) -> int:
    """Stage after an answer. `stage` is None for a card never reviewed."""
    if not known:
        return FIRST_STAGE
    if stage is None:
        return FIRST_STAGE
    return min(max(stage + 1, FIRST_STAGE), LAST_STAGE)


def interval_days(stage: int) -> int:
    return INTERVALS[min(max(stage, FIRST_STAGE), LAST_STAGE)]


def next_interval_days(stage: int | None, known: bool = True) -> int:
    """Days shown on the button: how far away the card goes after this answer."""
    return interval_days(next_stage(stage, known))


def next_review(stage: int | None, known: bool, today: date) -> tuple[int, date]:
    """New (stage, due date) counted from the user's own today."""
    new_stage = next_stage(stage, known)
    return new_stage, today + timedelta(days=interval_days(new_stage))
