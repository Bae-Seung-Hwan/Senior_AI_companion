"""대화 사용량(명세 6)·사용자 조회(명세 7). 지금 시각은 2026-12-03 목요일 오전 10시 (KST).

시연 사용자: u_123 어르신 "김영자 님", u_789 보호자 "지은 님" (딸로 연결).
"""

import uuid

import pytest

from conftest import SERVER_KEY

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}


def error(res):
    return res.status_code, res.json()["error"]["code"]


def today(client, user="u_123"):
    return client.get(f"/usage/{user}/today", headers=AUTH)


def record(client, **over):
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "conversation_id": "c_456",
         "started_at": "2026-12-03T09:50:00+09:00", **over}
    return client.post("/usage/conversations", json=b, headers=AUTH)


def subscribe(db, plan="premium", status="active", user=123):
    db.execute("INSERT INTO subscriptions (user_id, payer_id, plan, status) VALUES (%s, 789, %s, %s)",
               (user, plan, status))


# ─── 6-1 ─────────────────────────────────


def test_6_1_처음에는_10회_남음(client):
    res = today(client)
    assert res.status_code == 200
    assert res.json() == {"user_id": "u_123", "date": "2026-12-03", "limit": 10, "used": 0, "remaining": 10,
                          "allowed": True, "resets_at": "2026-12-04T00:00:00+09:00"}


def test_6_1_날짜는_사용자_시간대_자정_경계(client, clock):
    clock.set(2026, 12, 3, 23, 59)
    assert today(client).json()["date"] == "2026-12-03"
    clock.set(2026, 12, 4, 0, 0)
    assert today(client).json()["date"] == "2026-12-04"


def test_6_1_유료는_무제한(client, db):
    subscribe(db)
    body = today(client).json()
    assert (body["limit"], body["remaining"], body["allowed"]) == (None, None, True)


@pytest.mark.parametrize("status, ends, plan_limit", [
    ("trial", "trial_ends_at", 10), ("active", "current_period_end", 10),
    ("grace", "current_period_end", None),  # 스토어가 결제를 다시 해 보는 동안은 기간이 지나도 유료
])
def test_6_1_기간이_지난_체험_구독은_무료(client, db, status, ends, plan_limit):
    subscribe(db, plan="basic", status=status)
    db.execute(f"UPDATE subscriptions SET {ends} = '2026-12-03T09:59:00+09:00'")  # 지금(10시) 바로 전
    assert today(client).json()["limit"] == plan_limit
    db.execute(f"UPDATE subscriptions SET {ends} = '2026-12-03T10:01:00+09:00'")
    assert today(client).json()["limit"] is None


@pytest.mark.parametrize("status, plan_limit", [("trial", None), ("grace", None), ("canceled", 10), ("expired", 10)])
def test_6_1_체험_유예는_유료_끝난_구독은_무료(client, db, status, plan_limit):
    subscribe(db, plan="basic", status=status)
    assert today(client).json()["limit"] == plan_limit


def test_6_1_오류(client, db):
    assert error(today(client, "u_999")) == (404, "USER_NOT_FOUND")
    assert error(today(client, "abc")) == (404, "USER_NOT_FOUND")
    db.execute("UPDATE users SET deleted_at = now() WHERE id = 123")
    assert error(today(client)) == (404, "USER_NOT_FOUND")  # 탈퇴
    assert error(client.get("/usage/u_789/today", headers={"Authorization": "Bearer x"})) == (401, "UNAUTHORIZED")


# ─── 6-2 ─────────────────────────────────


def test_6_2_기록하면_201과_늘어난_횟수(client):
    res = record(client)
    assert res.status_code == 201
    assert res.json() == {"user_id": "u_123", "date": "2026-12-03", "limit": 10, "used": 1, "remaining": 9,
                          "allowed": True, "resets_at": "2026-12-04T00:00:00+09:00"}
    assert today(client).json()["used"] == 1


def test_6_2_같은_request_id는_세지_않음(client):
    rid = str(uuid.uuid4())
    assert record(client, request_id=rid).status_code == 201
    again = record(client, request_id=rid)
    assert again.status_code == 200 and again.json()["used"] == 1
    assert today(client).json()["used"] == 1


def test_6_2_같은_request_id는_그_날짜의_지금_횟수(client):
    rid = str(uuid.uuid4())
    record(client, request_id=rid)
    record(client)
    assert record(client, request_id=rid).json()["used"] == 2


def test_6_2_같은_request_id를_다른_사용자로_보내면_400(client, db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (124, 'senior', '이순자')")
    rid = str(uuid.uuid4())
    record(client, request_id=rid)
    assert error(record(client, request_id=rid, user_id="u_124")) == (400, "INVALID_REQUEST")


def test_6_2_한도를_넘어도_거절하지_않음(client):
    for _ in range(10):
        record(client)
    assert today(client).json()["allowed"] is False
    res = record(client)  # B 장애 때 허용한 대화를 늦게 기록
    assert res.status_code == 201
    body = res.json()
    assert (body["used"], body["remaining"], body["allowed"]) == (11, 0, False)


def test_6_2_늦게_기록해도_대화한_날짜로(client):
    # 어제 밤 대화를 B 장애 뒤 오늘 기록. 오늘 횟수는 그대로
    res = record(client, started_at="2026-12-02T23:30:00+09:00").json()
    assert (res["date"], res["used"], res["resets_at"]) == ("2026-12-02", 1, "2026-12-03T00:00:00+09:00")
    assert today(client).json()["used"] == 0


def test_6_2_48시간_전부터_10분_뒤까지는_받음(client):
    assert record(client, started_at="2026-12-01T10:00:00+09:00").json()["date"] == "2026-12-01"
    assert record(client, started_at="2026-12-03T10:10:00+09:00").status_code == 201


def test_6_2_다른_시간대로_보내도_사용자_시간대_날짜(client):
    # 2026-12-02T15:30Z = 12월 3일 00:30 KST
    assert record(client, started_at="2026-12-02T15:30:00+00:00").json()["date"] == "2026-12-03"


@pytest.mark.parametrize("over", [
    {"request_id": "x"},
    {"request_id": None},
    {"conversation_id": " "},
    {"conversation_id": 3},
    {"started_at": "2026-12-03T09:50:00"},  # 시간대 없음
    {"started_at": "어제"},
    {"started_at": "0001-01-01T00:00:00+09:00"},  # 사용자 시간대로 바꾸면 1년 1월 1일 전
    {"started_at": "9999-12-31T23:00:00-05:00"},  # 사용자 시간대로 바꾸면 9999년 뒤
    {"started_at": "9999-12-31T10:00:00+09:00"},  # 그날 다음 자정(resets_at)을 만들 수 없음
    {"started_at": "2026-12-01T09:59:00+09:00"},  # 지금(12/3 10시)보다 48시간 넘게 전
    {"started_at": "2026-12-03T10:11:00+09:00"},  # 10분 넘게 뒤
    {"user_id": ""},
])
def test_6_2_형식_오류는_400(client, over):
    assert error(record(client, **over)) == (400, "INVALID_REQUEST")


def test_6_2_없는_사용자는_404(client):
    assert error(record(client, user_id="u_999")) == (404, "USER_NOT_FOUND")


# ─── 7 ───────────────────────────────────


def test_7_어르신(client, db):
    db.execute("INSERT INTO regions (code, name) VALUES ('1168064000', '서울 강남구 역삼1동')")
    db.execute("UPDATE users SET region_code = '1168064000', phone = '+821012345678', birth_year = 1950"
               " WHERE id = 123")
    db.execute("INSERT INTO consent_events (user_id, consent_type, action, actor_id, created_at) VALUES"
               " (123, 'share_schedule', 'grant', 123, '2026-11-20T19:05:00+09:00'),"
               " (123, 'share_mood', 'grant', 123, '2026-11-20T19:05:00+09:00'),"
               " (123, 'share_mood', 'revoke', 123, '2026-11-21T09:30:00+09:00')")
    db.execute("UPDATE guardian_links SET linked_at = '2026-11-20T19:02:00+09:00'")
    db.execute("UPDATE user_preferences SET updated_at = '2026-11-20T19:00:00+09:00', tts_speed = 0.9,"
               " morning_time = '07:30' WHERE user_id = 123")
    db.execute("UPDATE users SET created_at = '2026-11-20T18:00:00+09:00'")
    res = client.get("/users/u_123", headers=AUTH)
    assert res.status_code == 200
    assert res.json() == {
        "user_id": "u_123", "role": "senior", "display_name": "김영자 님", "timezone": "Asia/Seoul",
        "area_name": "서울 강남구", "plan": "free",
        "guardians": [{"guardian_id": "u_789", "relation": "딸", "linked_at": "2026-11-20T19:02:00+09:00"}],
        "sharing": {
            "schedule": {"granted": True, "decided_at": "2026-11-20T19:05:00+09:00"},
            "health": {"granted": False, "decided_at": None},
            "mood": {"granted": False, "decided_at": "2026-11-21T09:30:00+09:00"},
        },
        "preferences": {
            "time_hints": {"morning": "07:30", "noon": "12:00", "evening": "18:00", "bedtime": "21:00"},
            "quiet_hours": {"start": "22:00", "end": "07:00"},
            "tts_speed": 0.9,
            "report_send_time": "21:00",
        },
        "updated_at": "2026-11-21T09:30:00+09:00",
    }
    assert "+8210" not in res.text and "1950" not in res.text and "역삼" not in res.text  # 개인정보는 넣지 않음


def test_7_보호자(client, db):
    db.execute("UPDATE user_preferences SET quiet_start = '23:00', quiet_end = '06:30' WHERE user_id = 789")
    body = client.get("/users/u_789", headers=AUTH).json()
    assert {k: body[k] for k in ("role", "display_name", "area_name", "plan", "guardians", "sharing",
                                 "preferences")} == {
        "role": "guardian", "display_name": "지은 님", "area_name": None, "plan": "free", "guardians": [],
        "sharing": None, "preferences": {"quiet_hours": {"start": "23:00", "end": "06:30"}}}


def test_7_설정_행이_없으면_기본값_방해_금지를_끄면_null(client, db):
    db.execute("DELETE FROM user_preferences WHERE user_id = 123")
    prefs = client.get("/users/u_123", headers=AUTH).json()["preferences"]
    assert prefs == {"time_hints": {"morning": "08:00", "noon": "12:00", "evening": "18:00", "bedtime": "21:00"},
                     "quiet_hours": {"start": "22:00", "end": "07:00"}, "tts_speed": 1.0,
                     "report_send_time": "21:00"}
    db.execute("INSERT INTO user_preferences (user_id, quiet_start, quiet_end) VALUES (123, NULL, NULL)")
    assert client.get("/users/u_123", headers=AUTH).json()["preferences"]["quiet_hours"] is None


def test_7_해제한_연결과_탈퇴한_보호자는_빼고_바뀐_시각에는_셈(client, db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '박민수'),"
               " (791, 'guardian', '탈퇴')")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id, relation) VALUES (123, 790, '아들'),"
               " (123, 791, '조카')")
    db.execute("UPDATE users SET deleted_at = now() WHERE id = 791")
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = '2026-12-03T09:00:00+09:00'"
               " WHERE guardian_id = 789")
    body = client.get("/users/u_123", headers=AUTH).json()
    assert [g["guardian_id"] for g in body["guardians"]] == ["u_790"]
    assert body["updated_at"] >= "2026-12-03T09:00:00+09:00"


def test_7_보호자가_탈퇴하면_바뀐_시각이_늘어남(client, db):
    db.execute("UPDATE guardian_links SET linked_at = '2026-11-20T19:02:00+09:00'")
    db.execute("UPDATE users SET created_at = '2026-11-20T18:00:00+09:00'")
    db.execute("DELETE FROM user_preferences WHERE user_id = 123")
    assert client.get("/users/u_123", headers=AUTH).json()["updated_at"] == "2026-11-20T19:02:00+09:00"
    db.execute("UPDATE users SET deleted_at = '2026-12-03T09:00:00+09:00' WHERE id = 789")
    body = client.get("/users/u_123", headers=AUTH).json()
    assert body["guardians"] == []
    assert body["updated_at"] == "2026-12-03T09:00:00+09:00"


def test_7_구독(client, db):
    subscribe(db, plan="basic", status="trial")
    assert client.get("/users/u_123", headers=AUTH).json()["plan"] == "basic"
    db.execute("UPDATE subscriptions SET status = 'expired'")
    assert client.get("/users/u_123", headers=AUTH).json()["plan"] == "free"


def test_7_지역_이름(db):
    from connect.profile import area_name
    assert area_name("서울 강남구 역삼1동") == "서울 강남구"
    assert area_name("경기 성남시 분당구 정자1동") == "경기 성남시 분당구"
    assert area_name("세종 조치원읍") == "세종"  # 두 마디여도 마지막은 행정동 (#100 리뷰)
    assert area_name("세종 한솔동") == "세종"
    assert area_name("세종") == "세종"
    assert area_name("  ") is None
    assert area_name(None) is None


def test_7_오류(client, db):
    assert error(client.get("/users/u_999", headers=AUTH)) == (404, "USER_NOT_FOUND")
    db.execute("UPDATE users SET deleted_at = now() WHERE id = 123")
    assert error(client.get("/users/u_123", headers=AUTH)) == (404, "USER_NOT_FOUND")
    assert error(client.get("/users/u_789", headers={"Authorization": "Bearer x"})) == (401, "UNAUTHORIZED")
