"""명세 1 할 일 등록 (POST /todos, A → B)."""

import uuid

import pytest

from conftest import SERVER_KEY

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}


def body(**over):
    return {
        "request_id": str(uuid.uuid4()),
        "user_id": "u_123",
        "kind": "appointment",
        "title": "치과 예약",
        "date": "2026-12-04",
        "time": "15:30",
        "time_hint": None,
        "repeat": None,
        "original_text": "내일 오후 세 시 반에 치과 예약 있어요",
        "source": {"conversation_id": "c_456", "message_id": "m_789"},
        **over,
    }


def post(client, b, headers=AUTH):
    return client.post("/todos", json=b, headers=headers)


def error(res):
    return res.status_code, res.json()["error"]["code"]


def test_한_번짜리_일정_등록(client, db):
    res = post(client, body())
    assert res.status_code == 201
    data = res.json()
    assert data == {"todo_id": data["todo_id"], "title": "치과 예약",
                    "next_at": "2026-12-04T15:30:00+09:00", "reminder": False}  # 폰에 보내는 발송기가 아직 없음
    # 어르신 계정에 source_type voice, 원문·대화 참조와 함께 저장
    saved = db.execute(
        "SELECT user_id, source_type, original_text, conversation_id, message_id FROM todos WHERE id = %s",
        (int(data["todo_id"][2:]),),
    ).fetchone()
    assert saved == (123, "voice", "내일 오후 세 시 반에 치과 예약 있어요", "c_456", "m_789")


def test_같은_request_id는_처음_결과_그대로(client, clock):
    b = body(kind="medication", title="혈압약", date=None, time=None, time_hint="morning", repeat={"freq": "daily"})
    first = post(client, b)
    clock.set(2026, 12, 5, 9, 0)  # 다음 알림이 바뀐 뒤에 재시도가 와도
    again = post(client, b)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()


def test_반복은_오늘부터_사용자_기본_시각으로(client, db):
    db.execute("UPDATE user_preferences SET morning_time = '07:30' WHERE user_id = 123")
    res = post(client, body(kind="medication", title="혈압약", date=None, time=None, time_hint="morning",
                            repeat={"freq": "daily"}))
    # 오전 10시라 오늘 아침은 지남 → 내일 07:30
    assert res.json()["next_at"] == "2026-12-04T07:30:00+09:00"
    assert db.execute("SELECT date, time, time_hint FROM todos").fetchone()[0].isoformat() == "2026-12-03"


def test_매주는_그_요일에만(client):
    res = post(client, body(title="복지관 노래교실", date=None, time="14:00", repeat={"freq": "weekly", "weekdays": ["MON", "THU"]}))
    assert res.json()["next_at"] == "2026-12-03T14:00:00+09:00"  # 오늘(목) 오후 2시
    res = post(client, body(title="수영", date=None, time="09:00", repeat={"freq": "weekly", "weekdays": ["THU"]}))
    assert res.json()["next_at"] == "2026-12-10T09:00:00+09:00"  # 오늘 9시는 지나서 다음 주 목요일


def test_시각_미정이면_알림_없음(client):
    res = post(client, body(kind="task", title="관리비 내기", time=None))
    assert res.status_code == 201
    assert (res.json()["next_at"], res.json()["reminder"]) == (None, False)


def test_같은_할_일은_409와_있는_id(client):
    first = post(client, body()).json()
    res = post(client, body(title=" 치과 예약 "))  # 앞뒤 공백은 빼고 비교
    assert error(res) == (409, "DUPLICATE_TODO")
    assert res.json()["error"]["existing_todo_id"] == first["todo_id"]
    # 시각만 다르면 다른 할 일
    assert post(client, body(time="16:00")).status_code == 201


def test_아침_약과_저녁_약은_다른_할_일(client):
    b = {"kind": "medication", "title": "혈압약", "date": None, "time": None, "repeat": {"freq": "daily"}}
    assert post(client, body(**b, time_hint="morning")).status_code == 201
    assert post(client, body(**b, time_hint="evening")).status_code == 201
    assert error(post(client, body(**b, time_hint="evening"))) == (409, "DUPLICATE_TODO")


@pytest.mark.parametrize("over, expected", [
    ({"title": "  "}, (400, "MISSING_TITLE")),
    ({"date": None}, (400, "MISSING_SCHEDULE")),
    ({"date": "2026-12-02"}, (400, "INVALID_DATE")),
    ({"date": "2026-12-03", "time": "09:00"}, (400, "INVALID_DATE")),  # 오늘 이미 지난 시각
    ({"time_hint": "morning"}, (400, "INVALID_REQUEST")),  # time과 둘 다
    ({"time": "9:30"}, (400, "INVALID_REQUEST")),
    ({"time": "24:00"}, (400, "INVALID_REQUEST")),
    ({"date": "2026-13-01"}, (400, "INVALID_REQUEST")),
    ({"kind": "meeting"}, (400, "INVALID_REQUEST")),
    ({"request_id": "abc"}, (400, "INVALID_REQUEST")),
    ({"original_text": ""}, (400, "INVALID_REQUEST")),
    ({"source": None}, (400, "INVALID_REQUEST")),
    ({"repeat": {"freq": "weekly"}}, (400, "INVALID_REQUEST")),
    ({"repeat": {"freq": "weekly", "weekdays": ["THURSDAY"]}}, (400, "INVALID_REQUEST")),
    # 문자열 칸에 배열·객체가 와도 500이 아니라 400 (PR #87 리뷰)
    ({"kind": ["task"]}, (400, "INVALID_REQUEST")),
    ({"kind": {"task": 1}}, (400, "INVALID_REQUEST")),
    ({"repeat": {"freq": ["daily"]}}, (400, "INVALID_REQUEST")),
    ({"repeat": {"freq": "weekly", "weekdays": [["MON"]]}}, (400, "INVALID_REQUEST")),
    ({"time": None, "time_hint": ["morning"]}, (400, "INVALID_REQUEST")),
    ({"time": None, "time_hint": {"morning": True}}, (400, "INVALID_REQUEST")),
    ({"user_id": "u_999"}, (404, "USER_NOT_FOUND")),
    ({"user_id": "abc"}, (404, "USER_NOT_FOUND")),
    ({"user_id": None}, (400, "INVALID_REQUEST")),
])
def test_요청_오류(client, over, expected):
    assert error(post(client, body(**over))) == expected


def test_JSON이_아니면_400(client):
    res = client.post("/todos", content=b"{not json", headers={**AUTH, "Content-Type": "application/json"})
    assert error(res) == (400, "INVALID_REQUEST")


def test_지운_할_일을_같은_request_id로_다시_보내면_처음_결과_그대로(client, db):
    # 명세 공통 재시도 규칙 (#92 제안 2): 지웠어도 새로 만들지 않고 처음 결과를 200으로
    b = body()
    first = post(client, b)
    db.execute("UPDATE todos SET deleted_at = now() WHERE id = %s", (int(first.json()["todo_id"][2:]),))
    again = post(client, b)
    assert (again.status_code, again.json()) == (200, first.json())
    assert db.execute("SELECT count(*) FROM todos").fetchone()[0] == 1


def test_보호자_계정은_403(client, db):
    # 보호자는 어르신의 할 일을 추가할 수 없음 (senior-todos.md, MVP). 시드 u_789는 보호자
    assert error(post(client, body(user_id="u_789"))) == (403, "NOT_SENIOR")
    assert db.execute("SELECT count(*) FROM todos").fetchone()[0] == 0


def test_다른_사람에게_쓴_request_id(client, db):
    db.execute("INSERT INTO users (role, name) VALUES ('senior', '이순자')")
    other = db.execute("SELECT max(id) FROM users").fetchone()[0]
    b = body()
    post(client, b)
    res = post(client, {**b, "user_id": f"u_{other}"})
    assert error(res) == (400, "INVALID_REQUEST")


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": SERVER_KEY}])
def test_서버_키가_없거나_틀리면_401(client, headers):
    assert error(post(client, body(), headers=headers)) == (401, "UNAUTHORIZED")


def test_사용자_시간대로_셈하고_그_오프셋으로_줌(client, db):
    # 한국 12/3 10:00 = 로스앤젤레스 12/2 17:00. "내일"·"지난 시각"도 그 사람 날짜로
    db.execute("UPDATE users SET timezone = 'America/Los_Angeles' WHERE id = 123")
    res = post(client, body(date="2026-12-02", time="18:00"))
    assert res.json()["next_at"] == "2026-12-02T18:00:00-08:00"
    assert error(post(client, body(date="2026-12-02", time="16:00"))) == (400, "INVALID_DATE")


@pytest.mark.parametrize("over", [
    {"title": "치과\x00예약"},
    {"original_text": "치과\x00예약"},
    {"source": {"conversation_id": "c_\x00", "message_id": "m_1"}},
])
def test_글자에_NUL이_있으면_400(client, over):
    # PostgreSQL text에 못 넣어서 500이 나면 A가 같은 실패를 세 번 다시 보냄 (#87 A 재리뷰)
    assert error(post(client, body(**over))) == (400, "INVALID_REQUEST")


@pytest.mark.parametrize("raw", ["[1, 2]", '"text"', "3"])
def test_본문이_객체가_아니면_그렇게_말함(client, raw):
    res = client.post("/todos", content=raw, headers={**AUTH, "Content-Type": "application/json"})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "요청 본문은 JSON 객체여야 합니다"


def test_같은_할_일이_그_사이_지워지면_다시_넣어_봄(client, db, monkeypatch):
    # 부딪친 뒤 찾을 때 원래 할 일이 지워진 경우: existing_todo_id: null인 409 대신 다시 넣어서 201
    from connect import todos

    first = post(client, body()).json()["todo_id"]
    real = todos._dup_id

    def gone_once(conn, user, v):
        db.execute("UPDATE todos SET deleted_at = now() WHERE id = %s", (int(first[2:]),))
        monkeypatch.setattr(todos, "_dup_id", real)  # 다음부터는 진짜로 찾음 (None을 돌려줌)

    monkeypatch.setattr(todos, "_dup_id", gone_once)
    res = post(client, body())
    assert res.status_code == 201
    assert res.json()["todo_id"] != first
