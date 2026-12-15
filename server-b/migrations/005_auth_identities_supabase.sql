-- #4 로그인: 앱 토큰(Supabase Auth JWT)의 sub를 우리 users에 잇도록 auth_identities.provider에 'supabase'를 더함
-- 이 PR 전의 docs/db/schema.sql로 만든 DB에 넣습니다. 새로 만드는 DB는 schema.sql에 이미 들어 있어서 넣지 않아도 됩니다.
-- 여러 번 넣어도 결과가 같습니다. 새 CHECK는 옛 값을 모두 받으므로 지금 데이터 그대로 만들 수 있습니다.

BEGIN;

ALTER TABLE auth_identities DROP CONSTRAINT IF EXISTS auth_identities_provider_check;
ALTER TABLE auth_identities ADD CONSTRAINT auth_identities_provider_check
    CHECK (provider IN ('kakao', 'apple', 'google', 'phone', 'supabase'));

COMMIT;
