from datetime import UTC, date, datetime

from app.core.clock import FixedClock, local_today
from app.tasks.buckets import (
    DONE,
    LATER,
    MISSED_BY_OTHERS,
    NOW,
    THIS_WEEK,
    TO_REVIEW,
    WAITING,
    Person,
    TaskView,
    bucket_of,
    describe,
    group_tasks,
    week_end,
)

WED = date(2026, 12, 30)
SUN = date(2027, 1, 3)
MON = date(2027, 1, 4)


def view(due=WED, mine="todo", others=(), can_review=False, tid=1, done=""):
    return TaskView(tid, due, mine, tuple(others), can_review, done)


def test_now_for_my_todo_due_today_missed_or_redo():
    assert bucket_of(view(due=WED), WED) == NOW
    assert bucket_of(view(due=date(2026, 12, 23)), WED) == NOW
    assert bucket_of(view(due=MON, mine="redo"), WED) == NOW


def test_to_review():
    task = view(mine=None, can_review=True, others=[Person("가온", "submitted")])
    assert bucket_of(task, WED) == TO_REVIEW


def test_missed_by_others():
    task = view(due=date(2026, 12, 28), mine=None, others=[Person("가온", "todo")])
    assert bucket_of(task, WED) == MISSED_BY_OTHERS


def test_this_week_and_later():
    assert bucket_of(view(due=date(2026, 12, 31)), WED) == THIS_WEEK
    assert bucket_of(view(due=date(2027, 1, 10)), WED) == LATER


def test_waiting():
    assert bucket_of(view(due=date(2026, 12, 31), mine="submitted"), WED) == WAITING


def test_done():
    assert bucket_of(view(mine="approved"), WED) == DONE
    assert bucket_of(view(mine=None, others=[Person("가온", "approved")]), WED) == DONE


def test_first_matching_group_wins():
    task = view(
        mine="redo",
        can_review=True,
        others=[Person("가온", "submitted"), Person("나래", "todo")],
        due=date(2026, 12, 25),
    )
    assert bucket_of(task, WED) == NOW
    task = view(
        mine=None,
        can_review=True,
        due=date(2026, 12, 25),
        others=[Person("가온", "submitted"), Person("나래", "todo")],
    )
    assert bucket_of(task, WED) == TO_REVIEW


def test_sunday_is_this_week_monday_is_later():
    assert week_end(WED) == SUN
    assert week_end(SUN) == SUN
    assert week_end(MON) == date(2027, 1, 10)
    assert bucket_of(view(due=SUN), WED) == THIS_WEEK
    assert bucket_of(view(due=MON), WED) == LATER


def test_different_time_zones_give_different_groups():
    clock = FixedClock(datetime(2026, 12, 30, 20, 0, tzinfo=UTC))
    seoul = local_today(clock, "Asia/Seoul")  # Dec 31
    la = local_today(clock, "America/Los_Angeles")  # Dec 30
    task = view(due=date(2026, 12, 31))
    assert bucket_of(task, seoul) == NOW
    assert bucket_of(task, la) == THIS_WEEK


def test_without_my_assignment_due_today_is_this_week():
    task = view(mine=None, due=WED, others=[Person("가온", "todo")])
    assert bucket_of(task, WED) == THIS_WEEK


def test_together_viewer_reviews_others_submission():
    task = view(mine="todo", due=SUN, can_review=True, others=[Person("가온", "submitted")])
    assert bucket_of(task, WED) == TO_REVIEW


def test_together_to_review_comes_before_waiting():
    task = view(mine="submitted", can_review=True, others=[Person("가온", "submitted")])
    assert bucket_of(task, WED) == TO_REVIEW


def test_together_others_missed_after_my_submission_waits():
    task = view(
        due=date(2026, 12, 28),
        mine="submitted",
        can_review=True,
        others=[Person("가온", "todo")],
    )
    assert bucket_of(task, WED) == WAITING
    task = view(due=date(2026, 12, 28), mine="approved", others=[Person("가온", "todo")])
    assert bucket_of(task, WED) == DONE


def test_missed_window_is_seven_days():
    others = [Person("가온", "todo")]
    assert (
        bucket_of(view(due=date(2026, 12, 23), mine=None, others=others), WED) == MISSED_BY_OTHERS
    )
    assert bucket_of(view(due=date(2026, 12, 22), mine=None, others=others), WED) == DONE


def test_row_counts_in_every_group():
    others = [Person("가온", "approved"), Person("나래", "todo")]
    info = describe(view(mine="submitted", due=SUN, others=others), WED)
    assert info.bucket == WAITING
    assert info.total == 3
    assert info.submitted_count == 2


def test_review_row_values_two_names_and_more():
    others = [Person("가온", "submitted"), Person("나래", "submitted"), Person("다솜", "submitted")]
    info = describe(view(mine=None, can_review=True, others=others), WED)
    assert info.waiting_count == 3
    assert info.submitted_count == 3
    assert info.total == 3
    assert info.waiting_names == ("가온", "나래")
    assert info.waiting_more == 1
    assert info.tag.key == "tasks.tag.submitted"


def test_missed_row_names():
    others = [Person("가온", "todo"), Person("나래", "approved")]
    info = describe(view(mine=None, due=date(2026, 12, 25), others=others), WED)
    assert info.missed_count == 1
    assert info.waiting_names == ("가온",)
    assert info.waiting_more == 0
    assert info.tag.key == "tasks.tag.missed"


def test_sorting_due_first_and_done_latest_first():
    tasks = [
        view(due=date(2027, 1, 20), tid=1),
        view(due=date(2027, 1, 10), tid=2),
        view(mine="approved", tid=3, done="2026-12-01T00:00:00+00:00"),
        view(mine="approved", tid=4, done="2026-12-20T00:00:00+00:00"),
    ]
    groups = group_tasks(tasks, WED)
    assert [r.view.task_id for r in groups[LATER]] == [2, 1]
    assert [r.view.task_id for r in groups[DONE]] == [4, 3]
    assert groups[NOW] == []


def test_my_missed_task_leaves_now_after_seven_days():
    assert bucket_of(view(due=date(2026, 12, 23)), WED) == NOW
    assert bucket_of(view(due=date(2026, 12, 22)), WED) == DONE
    assert bucket_of(view(due=date(2026, 12, 22), mine="redo"), WED) == NOW


def test_stale_unfinished_task_is_done_with_missed_tag():
    task = view(due=date(2026, 12, 1), mine=None, others=[Person("가온", "todo")])
    info = describe(task, WED)
    assert info.bucket == DONE
    assert info.tag == describe(view(due=date(2026, 12, 1), mine=None), WED).tag
    approved = view(due=date(2026, 12, 1), mine=None, others=[Person("가온", "approved")])
    assert describe(approved, WED).tag != info.tag


def test_past_due_with_nothing_to_do_is_done_not_this_week():
    task = view(due=date(2026, 12, 1), mine=None, others=[Person("가온", "submitted")])
    assert bucket_of(task, WED) == DONE
    task = view(due=date(2026, 12, 28), mine=None, others=[Person("가온", "submitted")])
    assert bucket_of(task, WED) == DONE


def test_task_without_assignments_is_done_with_missed_tag():
    task = view(due=MON, mine=None)
    info = describe(task, WED)
    assert info.bucket == DONE
    assert info.tag != describe(view(mine=None, others=[Person("가온", "approved")]), WED).tag


def test_others_redo_within_window_is_missed_by_others():
    task = view(
        due=date(2026, 12, 28), mine=None, can_review=False, others=[Person("가온", "redo")]
    )
    info = describe(task, WED)
    assert info.bucket == MISSED_BY_OTHERS
    assert info.missed_count == 1


def test_all_submitted_past_due_is_done_without_missed_tag():
    submitted = describe(
        view(due=date(2026, 12, 28), mine=None, others=[Person("가온", "submitted")]), WED
    )
    mixed = describe(
        view(
            due=date(2026, 12, 28),
            mine=None,
            others=[Person("가온", "submitted"), Person("나래", "approved")],
        ),
        WED,
    )
    missed = describe(view(due=date(2026, 12, 1), mine=None, others=[Person("가온", "todo")]), WED)
    assert submitted.bucket == mixed.bucket == DONE
    assert submitted.tag == mixed.tag
    assert submitted.tag != missed.tag


def test_teacher_without_assignment_sees_due_tag_this_week_and_later():
    today = describe(view(mine=None, due=WED, others=[Person("가온", "todo")]), WED)
    later = describe(view(mine=None, due=date(2027, 1, 10), others=[Person("가온", "todo")]), WED)
    assert today.bucket == THIS_WEEK and today.tag.key == "tasks.tag.due_today"
    assert later.bucket == LATER and later.tag.key == "tasks.tag.due_date"
    assert today.submitted_count == 0 and today.total == 1
