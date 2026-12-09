-- #92 반복 할 일은 시작일을 보지 않고 중복 확인 (PR #107)
-- 이 PR 전의 docs/db/schema.sql로 만든 DB에 넣습니다. 새로 만드는 DB는 schema.sql에 이미 들어 있어서 넣지 않아도 됩니다.
-- 여러 번 넣어도 결과가 같습니다.
--
-- todos_no_dup을 한 번짜리만 보게 바꿉니다. 옛 인덱스가 남아 있으면 반복 "혈압약" 뒤에 같은 날짜·시각·제목의
-- 한 번짜리 "혈압약"을 등록할 때 UniqueViolation이 나는데, B 코드는 한 번짜리끼리만 찾아서 500이 됩니다.
-- 새 인덱스는 옛 인덱스가 막던 것의 일부만 막으므로, 지금 데이터 그대로 만들 수 있습니다.

BEGIN;

DROP INDEX IF EXISTS todos_no_dup;
CREATE UNIQUE INDEX todos_no_dup ON todos (user_id, date, time, time_hint, title) NULLS NOT DISTINCT
    WHERE deleted_at IS NULL AND repeat_freq IS NULL;

-- 할 일 목록 조회는 옛 todos_no_dup을 같이 썼는데, 이제 반복이 빠져서 따로 둡니다
CREATE INDEX IF NOT EXISTS todos_user_date ON todos (user_id, date) WHERE deleted_at IS NULL;

COMMIT;
