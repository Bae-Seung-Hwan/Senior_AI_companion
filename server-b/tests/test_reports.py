"""하루 요약 수신 (명세 3, #48). 지금 시각은 2026-12-03 목요일 오전 10시 (KST).

시연 사용자: u_123 어르신 "김영자 님", u_789 보호자 "지은 님" (딸로 연결).
"""

import uuid

import pytest
from psycopg.rows import dict_row

from conftest import SERVER_KEY

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}
SCHEDULED = {"guardian_id": "u_789", "channel": "push", "kind": "report", "priority": "normal", "status": "scheduled",
             "scheduled_at": "2026-12-06T21:00:00+09:00"}


def error(res):
    return res.status_code, res.json()["error"]["code"]


def body(**over):
    return {"request_id": str(uuid.uuid4()), "user_id": "u_123", "date": "2026-12-02",
            "brief": "AI와 여섯 번 이야기를 나누셨어요.",
            "sections": {"schedule": "오후에 치과에 다녀오셨어요.", "health": "무릎이 조금 쑤신다고 하셨어요.",
                         "mood": "손주 이야기를 하시며 즐거워하셨어요."},
            "mood_level": "good", "stats": {"conversation_count": 6, "completed_todos": 2},
            "generated_at": "2026-12-02T21:00:00+09:00", **over}


def send(client, **over):
    return client.post("/guardian-reports/daily", json=body(**over), headers=AUTH)


def consent(db, kind, action="grant", user=123):
    db.execute("INSERT INTO consent_events (user_id, consent_type, action, actor_id) VALUES (%s, %s, %s, %s)",
               (user, f"share_{kind}", action, user))


def stored(db):
    return db.cursor(row_factory=dict_row).execute("SELECT * FROM daily_reports ORDER BY id").fetchall()


def test_받으면_202_보호자마다_예약(client, db):
    res = send(client)
    assert res.status_code == 202
    rid = res.json()["report_id"]
    assert rid.startswith("r_")
    assert res.json() == {"report_id": rid, "shared_sections": [], "deliveries": [SCHEDULED]}
    [r] = stored(db)
    assert (r["brief"], r["section_health"], r["mood_level"]) == ("AI와 여섯 번 이야기를 나누셨어요.",
                                                                  "무릎이 조금 쑤신다고 하셨어요.", "good")
    assert r["stats"] == {"conversation_count": 6, "completed_todos": 2}
    assert r["sent_at"] is None


def test_공유는_동의한_section만_기본은_없음(client, db):
    consent(db, "schedule")
    consent(db, "mood")
    consent(db, "health")
    consent(db, "health", "revoke")  # 최신 값이 철회
    assert send(client).json()["shared_sections"] == ["schedule", "mood"]


def test_공유_목록은_동의만_보고_내용은_보지_않음(client, db):
    # 기분 동의가 있으면 sections.mood가 비어도 mood_level은 보호자에게 감. 일정 동의면 completed_todos도.
    # 그래서 "무엇을 공유했나"는 동의만으로 셈 (#110 A 리뷰)
    consent(db, "schedule")
    consent(db, "mood")
    res = send(client, sections={"schedule": None, "mood": "  "})
    assert res.json()["shared_sections"] == ["schedule", "mood"]


def test_sections_없이도_받음(client, db):
    res = send(client, sections=None, stats=None)
    assert res.status_code == 202
    [r] = stored(db)
    assert (r["section_schedule"], r["stats"]) == (None, {})


def test_보호자가_없으면_deliveries_빈_목록(client, db):
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    res = send(client)
    assert res.status_code == 202
    assert res.json()["deliveries"] == []


def test_같은_날짜는_덮어쓰고_발송_줄은_하나(client, db):
    first = send(client).json()
    second = send(client, brief="AI와 일곱 번 이야기를 나누셨어요.", mood_level="low")
    assert second.status_code == 202
    assert second.json()["report_id"] == first["report_id"]
    assert second.json()["deliveries"] == [SCHEDULED]
    [r] = stored(db)
    assert (r["brief"], r["mood_level"]) == ("AI와 일곱 번 이야기를 나누셨어요.", "low")


def test_덮어쓸_때_새로_연결된_보호자만_줄을_더함(client, db):
    send(client)
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '박민수')")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, 790)")
    res = send(client)
    assert [d["guardian_id"] for d in res.json()["deliveries"]] == ["u_789", "u_790"]


def test_연결이_끊긴_보호자는_덮어써도_deliveries에_없음(client, db):
    send(client)
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert send(client, brief="AI와 일곱 번 이야기를 나누셨어요.").json()["deliveries"] == []


def test_늦게_도착한_옛_요약은_새_요약을_덮어쓰지_않음(client, db):
    new = send(client, brief="21:05 판", generated_at="2026-12-02T21:05:00+09:00").json()
    old = body(brief="21:00 판", generated_at="2026-12-02T21:00:00+09:00")
    res = client.post("/guardian-reports/daily", json=old, headers=AUTH)
    assert (res.status_code, res.json()["report_id"]) == (202, new["report_id"])
    assert stored(db)[0]["brief"] == "21:05 판"
    # 옛 판의 request_id도 기억해서, 재시도는 지금 요약을 돌려줌
    again = client.post("/guardian-reports/daily", json=old, headers=AUTH)
    assert (again.status_code, again.json()) == (202, res.json())
    # generated_at이 같으면 나중에 온 것으로 덮어씀
    send(client, brief="21:05 다시", generated_at="2026-12-02T21:05:00+09:00")
    assert stored(db)[0]["brief"] == "21:05 다시"


def test_같은_request_id_재전송이_잠금을_기다리는_사이_더_새_요약이_들어와도_되살리지_않음(client, db):
    # A가 rid1(v1)을 보냈는데 늦어서 같은 rid1(v1)을 다시 보냄. 재전송은 rid1을 못 찾은 채 요약 줄 잠금에서 기다리고,
    # 그사이 첫 요청이 커밋되고 rid2(v2)가 덮어씀 → 재전송이 v1을 다시 쓰면 안 됨 (#110 A 리뷰)
    import threading
    import time

    v1 = body(brief="v1")
    result = {}
    with db.transaction():
        # 첫 요청(rid1, v1)이 아직 커밋되지 않은 상태
        rep = db.execute(
            "INSERT INTO daily_reports (user_id, date, brief, mood_level, stats, generated_at)"
            " VALUES (123, '2026-12-02', 'v1', 'good', '{}', %s) RETURNING id", (v1["generated_at"],)).fetchone()[0]
        db.execute("INSERT INTO daily_report_requests (request_id, report_id) VALUES (%s, %s)", (v1["request_id"], rep))
        t = threading.Thread(target=lambda: result.update(
            res=client.post("/guardian-reports/daily", json=v1, headers=AUTH)))
        t.start()
        for _ in range(100):  # 재전송이 잠금에서 기다릴 때까지
            if db.execute("SELECT 1 FROM pg_locks WHERE NOT granted").fetchone():
                break
            time.sleep(0.05)
        else:
            raise AssertionError("재전송이 잠금에서 기다리지 않음")
        # 첫 요청 커밋 뒤 rid2(v2, 같은 generated_at)가 덮어쓴 것과 같음
        db.execute("UPDATE daily_reports SET brief = 'v2' WHERE id = %s", (rep,))
        db.execute("INSERT INTO daily_report_requests (request_id, report_id) VALUES (%s, %s)", (str(uuid.uuid4()), rep))
    t.join(10)
    assert result["res"].status_code == 202, result["res"].text
    assert stored(db)[0]["brief"] == "v2"


def test_다른_날짜는_따로(client, db):
    a = send(client).json()["report_id"]
    b = send(client, date="2026-12-03").json()["report_id"]
    assert a != b
    assert len(stored(db)) == 2


def test_같은_request_id는_새로_처리하지_않음(client, db):
    b = body()
    first = client.post("/guardian-reports/daily", json=b, headers=AUTH).json()
    again = client.post("/guardian-reports/daily", json={**b, "brief": "바뀐 내용"}, headers=AUTH)
    assert again.status_code == 202
    assert again.json() == first
    assert stored(db)[0]["brief"] == "AI와 여섯 번 이야기를 나누셨어요."


def test_덮어쓴_뒤_예전_request_id로_와도_지금_요약을_돌려줌(client, db):
    old = body()
    client.post("/guardian-reports/daily", json=old, headers=AUTH)
    send(client, brief="AI와 일곱 번 이야기를 나누셨어요.")
    res = client.post("/guardian-reports/daily", json=old, headers=AUTH)
    assert res.status_code == 202
    assert stored(db)[0]["brief"] == "AI와 일곱 번 이야기를 나누셨어요."  # 예전 내용으로 되돌리지 않음


def test_다른_사람에게_쓴_request_id는_400(client, db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (124, 'senior', '이순자')")
    b = body()
    client.post("/guardian-reports/daily", json=b, headers=AUTH)
    assert error(client.post("/guardian-reports/daily", json={**b, "user_id": "u_124"}, headers=AUTH)) == (
        400, "INVALID_REQUEST")


def test_이미_보낸_요약은_409(client, db):
    send(client)
    db.execute("UPDATE daily_reports SET sent_at = now()")
    assert error(send(client, brief="늦게 온 요약")) == (409, "ALREADY_SENT")
    assert stored(db)[0]["brief"] == "AI와 여섯 번 이야기를 나누셨어요."


def test_이미_보낸_뒤에도_예전_request_id_재시도는_202(client, db):
    b = body()
    first = client.post("/guardian-reports/daily", json=b, headers=AUTH).json()
    db.execute("UPDATE daily_reports SET sent_at = now()")
    res = client.post("/guardian-reports/daily", json=b, headers=AUTH)
    assert (res.status_code, res.json()["report_id"]) == (202, first["report_id"])


def test_보호자_계정은_403(client):
    assert error(send(client, user_id="u_789")) == (403, "NOT_SENIOR")


def test_없는_사용자는_404(client):
    assert error(send(client, user_id="u_999")) == (404, "USER_NOT_FOUND")


def test_서버_키가_없으면_401(client):
    assert client.post("/guardian-reports/daily", json=body()).status_code == 401


@pytest.mark.parametrize("over", [
    {"request_id": "abc"},
    {"date": "2026/12/02"},
    {"date": "20261202"},  # fromisoformat은 받지만 명세는 YYYY-MM-DD만
    {"date": "2026-W49-3"},
    {"brief": "  "},
    {"brief": None},
    {"sections": []},
    {"sections": {"health": 3}},
    {"mood_level": "great"},
    {"mood_level": None},
    {"stats": {"conversation_count": -1}},
    {"stats": {"completed_todos": "2"}},
    {"stats": {"conversation_count": True}},
    {"generated_at": "2026-12-02T21:00:00"},
    {"generated_at": None},
])
def test_형식_오류는_400(client, db, over):
    assert error(send(client, **over)) == (400, "INVALID_REQUEST")
    assert stored(db) == []
