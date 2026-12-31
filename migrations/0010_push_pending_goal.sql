-- 알림을 밤에 보류할 때 어느 목표인지, 누가 했는지 적어 둡니다.
ALTER TABLE push_pending ADD COLUMN goal_id INTEGER;
ALTER TABLE push_pending ADD COLUMN actor_id INTEGER REFERENCES users (id);
