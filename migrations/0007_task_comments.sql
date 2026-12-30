-- 질문을 붙인 사람, 할 일 댓글
ALTER TABLE tasks ADD COLUMN question_by INTEGER REFERENCES users (id);

CREATE TABLE task_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks (id),
    user_id INTEGER NOT NULL REFERENCES users (id),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_task_comments_task ON task_comments (task_id);
