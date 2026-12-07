-- 로컬·시연용 사용자. docs/db/schema.sql을 넣은 다음에 넣습니다 (README "로컬에서 띄우기").
-- 앱(app/src/api/config.ts)과 mock의 기본 사용자 u_123(어르신)·u_789(보호자)와 같은 id
INSERT INTO users (id, role, name, display_name, timezone) OVERRIDING SYSTEM VALUE VALUES
    (123, 'senior', '김영자', '김영자 님', 'Asia/Seoul'),
    (789, 'guardian', '박지은', '지은 님', 'Asia/Seoul')
ON CONFLICT (id) DO NOTHING;
-- 위에서 id를 직접 넣었으니 다음 가입자 id가 겹치지 않게
SELECT setval(pg_get_serial_sequence('users', 'id'), (SELECT max(id) FROM users));

INSERT INTO user_preferences (user_id) VALUES (123), (789) ON CONFLICT DO NOTHING;
INSERT INTO guardian_links (senior_id, guardian_id, relation)
SELECT 123, 789, '딸'
 WHERE NOT EXISTS (SELECT 1 FROM guardian_links WHERE senior_id = 123 AND guardian_id = 789 AND status = 'active');
