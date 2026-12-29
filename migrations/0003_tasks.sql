-- 할 일, 배정, 제출한 글, 확인
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    created_by INTEGER NOT NULL REFERENCES users (id),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    due_date TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_tasks_subject ON tasks (subject_id);

CREATE TABLE task_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks (id),
    user_id INTEGER NOT NULL REFERENCES users (id),
    status TEXT NOT NULL DEFAULT 'todo',
    first_submitted_on TEXT,
    UNIQUE (task_id, user_id)
);

CREATE INDEX idx_task_assignments_user ON task_assignments (user_id, status);

CREATE TABLE task_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES task_assignments (id),
    body TEXT NOT NULL DEFAULT '',
    link TEXT,
    submitted_on TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_task_submissions_assignment ON task_submissions (assignment_id);

CREATE TABLE task_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL UNIQUE REFERENCES task_submissions (id),
    reviewer_id INTEGER NOT NULL REFERENCES users (id),
    result TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
