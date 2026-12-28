-- 과목, 참여자, 초대
CREATE TABLE subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_by INTEGER NOT NULL REFERENCES users (id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('learn', 'solo', 'together')),
    archived_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_subjects_created_by ON subjects (created_by);

CREATE TABLE subject_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    user_id INTEGER NOT NULL REFERENCES users (id),
    role TEXT NOT NULL CHECK (role IN ('learner', 'helper')),
    joined_at TEXT NOT NULL,
    left_at TEXT,
    UNIQUE (subject_id, user_id)
);

CREATE INDEX idx_subject_members_user ON subject_members (user_id);

CREATE TABLE subject_invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects (id),
    token_hash TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('learner', 'helper')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE INDEX idx_subject_invites_subject ON subject_invites (subject_id);
