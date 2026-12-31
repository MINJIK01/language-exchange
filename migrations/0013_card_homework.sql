-- 카드 숙제: 할 일의 숙제 종류, 낼 때의 카드 줄, 제출의 답
ALTER TABLE tasks ADD COLUMN homework_kind TEXT;

CREATE TABLE task_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks (id),
    card_id INTEGER NOT NULL,
    front TEXT NOT NULL,
    reading TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL,
    UNIQUE (task_id, card_id),
    UNIQUE (task_id, position)
);

CREATE TABLE task_card_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL REFERENCES task_submissions (id),
    task_card_id INTEGER NOT NULL REFERENCES task_cards (id),
    body TEXT NOT NULL DEFAULT '',
    UNIQUE (submission_id, task_card_id)
);
