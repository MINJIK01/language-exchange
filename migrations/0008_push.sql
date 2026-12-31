-- 알림: 기기, 종류별 설정, night 저장분, 마감 알림 보낸 기록
-- device_key: 기기 쿠키 값의 SHA-256입니다. 이 기기의 등록만 지울 때 씁니다.
CREATE TABLE push_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    device_key TEXT NOT NULL UNIQUE,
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
    subject_id INTEGER REFERENCES subjects (id),
    -- task_id, comment_id에는 REFERENCES를 걸지 않습니다. 걸면 보류된 알림이 있는 할 일·댓글을 지울 때 외래 키 오류가 납니다.
    task_id INTEGER,
    comment_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_push_pending_user ON push_pending (user_id);

CREATE TABLE push_deadline_sent (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    date TEXT NOT NULL,
    UNIQUE (user_id, date)
);
