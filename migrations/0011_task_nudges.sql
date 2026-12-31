-- 재촉 기록 (할 일을 지워도 그날 횟수가 남도록 task_id에는 REFERENCES를 두지 않는다)
CREATE TABLE task_nudges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    task_id INTEGER NOT NULL,
    sender_id INTEGER NOT NULL REFERENCES users (id),
    recipient_id INTEGER NOT NULL REFERENCES users (id),
    local_date TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_task_nudges_subject ON task_nudges (subject_id);

CREATE INDEX idx_task_nudges_recipient_day ON task_nudges (recipient_id, subject_id, local_date);
