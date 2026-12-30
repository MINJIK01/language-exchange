from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal

Range = tuple[int, int]


def merge_ranges(ranges: Iterable[Range]) -> list[Range]:
    """겹치거나 이어진 범위(양 끝 포함)를 합쳐 정렬해 돌려줍니다."""
    merged: list[Range] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1] + 1:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def count_numbers(ranges: Iterable[Range]) -> int:
    return sum(end - start + 1 for start, end in merge_ranges(ranges))


def count_pending(confirmed: Iterable[Range], pending: Iterable[Range]) -> int:
    """확인된 번호를 뺀, 확인을 기다리는 번호의 개수."""
    confirmed = list(confirmed)
    return count_numbers([*confirmed, *pending]) - count_numbers(confirmed)


def percent(done: int, total: int) -> int:
    """내림한 퍼센트. 다 끝났을 때만 100."""
    if total <= 0:
        return 0
    if done >= total:
        return 100
    return min(99, max(0, done) * 100 // total)


@dataclass(frozen=True)
class Progress:
    done: int
    total: int
    percent: int
    pending: int


def progress(confirmed: Iterable[Range], pending: Iterable[Range], total: int) -> Progress:
    """막대 옆 글자("124쪽 · 39%")를 만들 값을 돌려줍니다."""
    confirmed = list(confirmed)
    done = count_numbers(confirmed)
    return Progress(
        done=done,
        total=total,
        percent=percent(done, total),
        pending=count_pending(confirmed, pending),
    )


@dataclass(frozen=True)
class DailyAmount:
    status: Literal["none", "overdue", "per_day"]
    amount: int = 0


def daily_amount(remaining: int, goal_date: date, today: date) -> DailyAmount:
    """남은 양을 오늘을 포함한 남은 날로 나누어 올림합니다."""
    if remaining <= 0:
        return DailyAmount("none")
    days_left = (goal_date - today).days + 1
    if days_left <= 0:
        return DailyAmount("overdue")
    return DailyAmount("per_day", -(-remaining // days_left))


def next_start(end_numbers: Iterable[int]) -> int:
    """이 목표 할 일들의 가장 큰 끝 번호 + 1, 없으면 1."""
    return max(end_numbers, default=0) + 1


def split_ranges(
    assignments: Iterable[tuple[str, int | None, int | None]],
) -> tuple[list[Range], list[Range]]:
    """(상태, 시작, 끝) 목록에서 확인된 범위와 확인을 기다리는 범위를 나눕니다.

    다시 해 줘(redo)나 아직 안 낸 할 일, 범위 없는 할 일은 세지 않습니다.
    """
    confirmed: list[Range] = []
    pending: list[Range] = []
    for status, start, end in assignments:
        if start is None or end is None:
            continue
        if status == "approved":
            confirmed.append((start, end))
        elif status == "submitted":
            pending.append((start, end))
    return confirmed, pending
