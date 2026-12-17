-- 기존 관심사 요청에는 처음 응답의 목록이 없으므로 NULL로 남겨 둡니다.
ALTER TABLE interest_requests ADD COLUMN IF NOT EXISTS interests_snapshot jsonb;
