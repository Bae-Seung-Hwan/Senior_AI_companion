-- #39 어르신 프로필 수정: 이름·호칭·생년·동네를 마지막으로 바꾼 시각. 명세 7 updated_at이 이 값도 봄
-- 이 PR 전의 docs/db/schema.sql로 만든 DB에 넣습니다. 새로 만드는 DB는 schema.sql에 이미 들어 있습니다.
-- 여러 번 넣어도 결과가 같습니다. 이미 있는 사용자는 null(가입 뒤 바꾼 적 없음)로 시작합니다.

BEGIN;

ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_updated_at timestamptz;

COMMIT;
