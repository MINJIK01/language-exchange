-- 최종 목표, 할 일 범위, 목표 달성 제출·확인
CREATE TABLE subject_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    text TEXT NOT NULL,
    target_date TEXT,
    total INTEGER,
    unit TEXT,
    created_by INTEGER NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE INDEX idx_subject_goals_subject ON subject_goals (subject_id);

CREATE UNIQUE INDEX idx_subject_goals_current ON subject_goals (subject_id) WHERE ended_at IS NULL;

ALTER TABLE tasks ADD COLUMN goal_id INTEGER REFERENCES subject_goals (id);

ALTER TABLE tasks ADD COLUMN range_start INTEGER;

ALTER TABLE tasks ADD COLUMN range_end INTEGER;

CREATE INDEX idx_tasks_goal ON tasks (goal_id);

CREATE TABLE goal_achievements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL REFERENCES subject_goals (id),
    user_id INTEGER NOT NULL REFERENCES users (id),
    status TEXT NOT NULL DEFAULT 'todo',
    UNIQUE (goal_id, user_id)
);

CREATE INDEX idx_goal_achievements_user ON goal_achievements (user_id, status);

CREATE TABLE goal_achievement_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    achievement_id INTEGER NOT NULL REFERENCES goal_achievements (id),
    body TEXT NOT NULL DEFAULT '',
    link TEXT,
    submitted_on TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_goal_achievement_submissions_achievement ON goal_achievement_submissions (achievement_id);

CREATE TABLE goal_achievement_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL UNIQUE REFERENCES goal_achievement_submissions (id),
    reviewer_id INTEGER NOT NULL REFERENCES users (id),
    result TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
