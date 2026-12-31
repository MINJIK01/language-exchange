-- 공부 카드: 과목별 카드 표, 알림 마지막 발송 기록, 과목의 카드 설정
CREATE TABLE cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    front TEXT NOT NULL,
    back TEXT NOT NULL DEFAULT '',
    example TEXT NOT NULL DEFAULT '',
    memo TEXT NOT NULL DEFAULT '',
    reading TEXT NOT NULL DEFAULT '',
    reading_edited INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL,
    filled_by INTEGER REFERENCES users (id),
    filled_at TEXT,
    UNIQUE (subject_id, front)
);

CREATE INDEX idx_cards_subject_back ON cards (subject_id, back);

CREATE TABLE card_notice_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipient_id INTEGER NOT NULL REFERENCES users (id),
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    kind TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    UNIQUE (recipient_id, subject_id, kind)
);

ALTER TABLE subjects ADD COLUMN cards_enabled INTEGER NOT NULL DEFAULT 0;
ALTER TABLE subjects ADD COLUMN card_reading TEXT;
ALTER TABLE push_pending ADD COLUMN card_id INTEGER;
