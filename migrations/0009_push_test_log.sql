-- 시험 알림을 보낸 기록입니다. 1분에 5번까지로 막을 때 셉니다.
CREATE TABLE push_test_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL
);

CREATE INDEX idx_push_test_log_user ON push_test_log (user_id, created_at);
