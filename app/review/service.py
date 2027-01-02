"""Review: which cards are due today, how many, and saving an answer."""

from dataclasses import dataclass
from datetime import timedelta

from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.review.schedule import next_review

NEW_CARDS_PER_DAY = 10

ReviewCard = dict[str, Value]


@dataclass(frozen=True)
class ReviewCounts:
    total: int
    by_subject: dict[int, int]


def _user_today(db: Database, clock: Clock, user_id: int):
    rows = db.execute("SELECT timezone FROM users WHERE id = ?", (user_id,)).rows
    return local_today(clock, str(rows[0]["timezone"]) if rows else "UTC")


# A card is reviewed by a student (learner role) who is still in a subject that has cards on
# and is not archived. Cards without a back, and teachers' and supervisors' views, never show.
_QUEUE_SQL = """
WITH eligible AS (
    SELECT c.id, c.subject_id, c.front, c.back, c.reading, c.example, c.memo, c.created_at,
           p.stage, p.due_date
    FROM cards c
    JOIN subjects s ON s.id = c.subject_id AND s.cards_enabled = 1 AND s.archived_at IS NULL
    JOIN subject_members m ON m.subject_id = s.id AND m.user_id = ?1
        AND m.role = 'learner' AND m.left_at IS NULL
    LEFT JOIN card_progress p ON p.card_id = c.id AND p.user_id = ?1
    WHERE c.back <> ''
        AND (p.id IS NULL OR p.due_date <= ?2)
), ranked AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY (stage IS NULL) ORDER BY created_at, id
    ) AS rn
    FROM eligible
)
SELECT * FROM ranked
WHERE (?3 IS NULL OR subject_id = ?3)
    AND (stage IS NOT NULL OR rn <= MAX(0, ?4 - COALESCE(
        (SELECT SUM(new_count) FROM review_days WHERE user_id = ?1 AND review_date = ?2), 0)))
"""


def _queue_rows(db: Database, clock: Clock, user_id: int, subject_id: int | None):
    today = _user_today(db, clock, user_id).isoformat()
    return db.execute(
        _QUEUE_SQL + " ORDER BY (stage IS NULL), due_date, created_at, id",
        (user_id, today, subject_id, NEW_CARDS_PER_DAY),
    ).rows


def today_queue(
    db: Database, clock: Clock, user_id: int, subject_id: int | None = None
) -> list[ReviewCard]:
    """Today's cards in order: oldest due date first, then new cards by creation."""
    return _queue_rows(db, clock, user_id, subject_id)


def today_counts(db: Database, clock: Clock, user_id: int) -> ReviewCounts:
    """Cards to review today, in total and per subject, in a fixed number of queries."""
    by_subject: dict[int, int] = {}
    for row in _queue_rows(db, clock, user_id, None):
        sid = int(row["subject_id"])  # type: ignore[arg-type]
        by_subject[sid] = by_subject.get(sid, 0) + 1
    return ReviewCounts(total=sum(by_subject.values()), by_subject=by_subject)


def tomorrow_count(db: Database, clock: Clock, user_id: int) -> int:
    """Cards already scheduled for tomorrow."""
    tomorrow = (_user_today(db, clock, user_id) + timedelta(days=1)).isoformat()
    return int(
        db.execute(
            "SELECT COUNT(*) AS n FROM card_progress p"
            " JOIN cards c ON c.id = p.card_id"
            " JOIN subjects s ON s.id = c.subject_id AND s.cards_enabled = 1"
            " AND s.archived_at IS NULL"
            " JOIN subject_members m ON m.subject_id = s.id AND m.user_id = p.user_id"
            " AND m.role = 'learner' AND m.left_at IS NULL"
            " WHERE p.user_id = ? AND p.due_date = ? AND c.back <> ''",
            (user_id, tomorrow),
        ).rows[0]["n"]  # type: ignore[arg-type]
    )


def save_answer(
    db: Database,
    clock: Clock,
    user_id: int,
    card_id: int,
    known: bool,
    stage: int | None,
    due_date: str | None,
) -> bool:
    """Save an answer; `stage` and `due_date` are what the form showed (None for a new card).

    Changes nothing, and returns False, when the stored progress differs from that or the card
    is gone or not reviewable by the user.
    """
    today = _user_today(db, clock, user_id)
    new_stage, new_due = next_review(stage, known, today)
    today_s, due_s = today.isoformat(), new_due.isoformat()
    allowed = (
        "EXISTS (SELECT 1 FROM cards c JOIN subjects s ON s.id = c.subject_id"
        " AND s.cards_enabled = 1 AND s.archived_at IS NULL"
        " JOIN subject_members m ON m.subject_id = s.id AND m.user_id = ?"
        " AND m.role = 'learner' AND m.left_at IS NULL WHERE c.id = ?)"
    )
    if stage is None or due_date is None:
        unchanged = "NOT EXISTS (SELECT 1 FROM card_progress WHERE user_id = ? AND card_id = ?)"
        unchanged_params: tuple[Value, ...] = (user_id, card_id)
        write = (
            "INSERT OR IGNORE INTO card_progress"
            " (user_id, card_id, stage, due_date, last_reviewed_on)"
            f" SELECT ?, id, ?, ?, ? FROM cards WHERE id = ? AND {allowed}",
            (user_id, new_stage, due_s, today_s, card_id, user_id, card_id),
        )
    else:
        unchanged = (
            "EXISTS (SELECT 1 FROM card_progress WHERE user_id = ? AND card_id = ?"
            " AND stage = ? AND due_date = ? AND due_date <= ?)"
        )
        unchanged_params = (user_id, card_id, stage, due_date, today_s)
        write = (
            "UPDATE card_progress SET stage = ?, due_date = ?, last_reviewed_on = ?"
            " WHERE user_id = ? AND card_id = ? AND stage = ? AND due_date = ? AND due_date <= ?",
            (new_stage, due_s, today_s, user_id, card_id, stage, due_date, today_s),
        )
    # The day's counts go first so they see the progress as the form saw it.
    count = (
        "INSERT INTO review_days"
        " (user_id, subject_id, review_date, seen_count, known_count, new_count)"
        " SELECT ?, subject_id, ?, 1, ?, ? FROM cards"
        f" WHERE id = ? AND {allowed} AND {unchanged}"
        " ON CONFLICT (user_id, subject_id, review_date) DO UPDATE SET"
        " seen_count = seen_count + 1, known_count = known_count + excluded.known_count,"
        " new_count = new_count + excluded.new_count",
        (
            user_id,
            today_s,
            int(known),
            int(stage is None or due_date is None),
            card_id,
            user_id,
            card_id,
            *unchanged_params,
        ),
    )
    counted, _ = db.batch([count, write])
    return counted.rows_affected > 0
