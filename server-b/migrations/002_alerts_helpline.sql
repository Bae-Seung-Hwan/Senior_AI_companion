-- #109 긴급 알림 어르신 선택에 109 상담 전화(helpline_requested)를 더함
-- 이 PR 전의 docs/db/schema.sql로 만든 DB에 넣습니다. 새로 만드는 DB는 schema.sql에 이미 들어 있어서 넣지 않아도 됩니다.
-- 여러 번 넣어도 결과가 같습니다.
--
-- 옛 CHECK가 남아 있으면 A가 4-2에 helpline_requested를 보낼 때 B 코드는 받는데 DB가 막아서 500이 됩니다.
-- 새 CHECK는 옛 값을 모두 받으므로 지금 데이터 그대로 만들 수 있습니다.

BEGIN;

ALTER TABLE alerts DROP CONSTRAINT IF EXISTS alerts_user_response_check;
ALTER TABLE alerts ADD CONSTRAINT alerts_user_response_check CHECK (user_response IN (
    'pending', 'call_119_requested', 'guardian_call_requested', 'guardian_check_requested', 'helpline_requested',
    'dismissed', 'no_response'));

COMMIT;
