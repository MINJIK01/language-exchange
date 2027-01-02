-- 복습: 사람별 카드 진도, 복습한 날 기록
CREATE TABLE card_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    card_id INTEGER NOT NULL REFERENCES cards (id) ON DELETE CASCADE,
    stage INTEGER NOT NULL,
    due_date TEXT NOT NULL,
    last_reviewed_on TEXT NOT NULL,
    UNIQUE (user_id, card_id)
);

CREATE INDEX idx_card_progress_due ON card_progress (user_id, due_date);

CREATE TABLE review_days (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    review_date TEXT NOT NULL,
    seen_count INTEGER NOT NULL DEFAULT 0,
    known_count INTEGER NOT NULL DEFAULT 0,
    new_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE (user_id, subject_id, review_date)
);
