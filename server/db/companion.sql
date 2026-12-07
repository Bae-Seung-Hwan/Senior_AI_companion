-- A 서버(companion) 전용 스키마 (docs/tech-stack.md 2장). B는 읽지 않는다.
-- 서버가 켜질 때 그대로 실행한다 (companion/db.py ensure_schema). 여러 번 실행해도 결과가 같아야 한다.
-- 사용자 id는 명세의 문자열("u_123") 그대로 쓴다. B의 public.users를 참조하지 않는다 (A는 B DB를 직접 보지 않음).

CREATE SCHEMA IF NOT EXISTS companion;

-- 대화 하나. day: 시작한 날짜(한국 시각). 자정을 넘겨도 나누지 않는다 (하루 요약 배치의 "하루", #29)
CREATE TABLE IF NOT EXISTS companion.conversations (
    user_id         text        NOT NULL,
    conversation_id text        NOT NULL,
    day             date        NOT NULL,
    started_at      timestamptz NOT NULL,
    PRIMARY KEY (user_id, conversation_id)
);
CREATE INDEX IF NOT EXISTS conversations_user_day ON companion.conversations (user_id, day);

-- [민감] 한 마디. 어르신 말(senior)과 AI 말(ai). handled_by: 어느 기능이 답했는지 (AI 말만)
-- 보관 기간은 아직 정하지 않았다 (#18 "민감정보 취급 방침")
CREATE TABLE IF NOT EXISTS companion.turns (
    id              bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         text        NOT NULL,
    conversation_id text        NOT NULL,
    speaker         text        NOT NULL CHECK (speaker IN ('senior', 'ai')),
    text            text        NOT NULL,
    at              timestamptz NOT NULL,
    handled_by      text,
    FOREIGN KEY (user_id, conversation_id) REFERENCES companion.conversations ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS turns_conversation ON companion.turns (user_id, conversation_id, id);

-- B에 못 보낸 대화 기록(명세 6-2). 24시간 안에 같은 request_id로 다시 보낸다. 본문에 대화 원문은 없다
CREATE TABLE IF NOT EXISTS companion.usage_queue (
    request_id text        PRIMARY KEY,
    user_id    text        NOT NULL,
    body       jsonb       NOT NULL,
    queued_at  timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_queue_user ON companion.usage_queue (user_id, queued_at);

-- B에 아직 다 보내지 못한 긴급 알림(명세 4-1)과 어르신 선택(4-2). 다 보내면 지운다.
-- owner: 이 줄을 맡은 서버 프로세스 (켤 때마다 새 값). 맡은 서버가 꺼지면 다른 서버가 넘겨받아 보낸다
--        (켤 때, 또는 2분 동안 아무도 고치지 않았을 때. companion/safety/outbox.py).
-- version: 고칠 때마다 1씩. 넘겨받은 서버가 읽은 뒤 옛 서버가 4-2를 더했으면 지우지 않으려고
-- [민감] post_body의 evidence에 어르신이 한 말이 들어 있다
CREATE TABLE IF NOT EXISTS companion.alert_outbox (
    request_id    text        PRIMARY KEY,                 -- 4-1의 request_id
    user_id       text        NOT NULL,
    owner         text        NOT NULL,
    post_body     jsonb       NOT NULL,
    alert_id      text,                                    -- 4-1이 받아들여지면 B가 준 id
    post_gave_up  boolean     NOT NULL DEFAULT false,      -- 다시 보내도 같은 4xx라 그만둠
    response_body jsonb,                                   -- 4-2 (어르신이 고른 것)
    response_sent boolean     NOT NULL DEFAULT false,
    version       integer     NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);
