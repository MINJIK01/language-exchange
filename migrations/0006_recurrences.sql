-- 반복 할 일, 만들어진 날짜 기록, 과목 보관 해제 시각
CREATE TABLE task_recurrences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    created_by INTEGER NOT NULL REFERENCES users (id),
    title TEXT NOT NULL,
    description TEXT,
    question TEXT,
    weekdays TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT,
    per_amount INTEGER,
    goal_id INTEGER REFERENCES subject_goals (id),
    stopped_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_task_recurrences_subject ON task_recurrences (subject_id);

CREATE TABLE recurrence_occurrences (
    recurrence_id INTEGER NOT NULL REFERENCES task_recurrences (id),
    occ_date TEXT NOT NULL,
    task_id INTEGER REFERENCES tasks (id),
    UNIQUE (recurrence_id, occ_date)
);

ALTER TABLE tasks ADD COLUMN recurrence_id INTEGER REFERENCES task_recurrences (id);

ALTER TABLE tasks ADD COLUMN occurrence_date TEXT;

CREATE INDEX idx_tasks_recurrence ON tasks (recurrence_id, occurrence_date);

ALTER TABLE subjects ADD COLUMN unarchived_at TEXT;
