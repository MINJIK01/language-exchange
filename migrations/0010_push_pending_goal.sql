-- 목표 달성 제출·확인 알림을 밤에 보류할 때 어느 목표인지 적어 둡니다.
ALTER TABLE push_pending ADD COLUMN goal_id INTEGER;
