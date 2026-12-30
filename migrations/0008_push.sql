-- 알림: 기기, 종류별 설정, night 저장분, 마감 알림 보낸 기록
CREATE TABLE push_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_push_devices_user ON push_devices (user_id);

CREATE TABLE push_prefs (
    user_id INTEGER NOT NULL REFERENCES users (id),
    kind TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, kind)
);

CREATE TABLE push_pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    kind TEXT NOT NULL,
    task_id INTEGER REFERENCES tasks (id),
    comment_id INTEGER REFERENCES task_comments (id),
    created_at TEXT NOT NULL
);

CREATE INDEX idx_push_pending_user ON push_pending (user_id);

CREATE TABLE push_deadline_sent (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    date TEXT NOT NULL,
    UNIQUE (user_id, date)
);
