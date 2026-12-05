"""어르신 앱 할 일 API: 회차 목록 (T1), 끝냄, 되돌리기. 앱(app/src/api/b.ts)이 지금 쓰는 경로·모양."""

import uuid

from conftest import SERVER_KEY, make_client

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}


def add(client, **over):
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "task", "title": "할 일", "date": "2026-12-03",
         "time": None, "time_hint": None, "repeat": None, "original_text": "말", "source": {}, **over}
    res = client.post("/todos", json=b, headers=AUTH)
    assert res.status_code == 201, res.text
    return res.json()["todo_id"]


def todos(client, date=None, user="u_123"):
    q = {"user_id": user, **({"date": date} if date else {})}
    res = client.get("/senior/todos", params=q)
    assert res.status_code == 200, res.text
    return res.json()


def done(client, todo_id, date="2026-12-03", user="u_123", **over):
    b = {"request_id": str(uuid.uuid4()), "user_id": user, "occurrence_date": date, "source": "tap", **over}
    return client.post(f"/senior/todos/{todo_id}/completions", json=b)


def error(res):
    return res.status_code, res.json()["error"]["code"]


def test_그날_회차를_시각_순으로_시각_미정은_맨_뒤(client, db):
    db.execute("UPDATE user_preferences SET morning_time = '07:30' WHERE user_id = 123")
    untimed = add(client, title="관리비 내기")
    dentist = add(client, kind="appointment", title="치과 예약", time="15:30")
    pill = add(client, kind="medication", title="혈압약", date=None, time_hint="morning", repeat={"freq": "daily"})
    add(client, title="내일 일", date="2026-12-04", time="09:00")
    add(client, title="월요일만", date=None, time="11:00", repeat={"freq": "weekly", "weekdays": ["MON"]})

    data = todos(client)
    assert data["date"] == "2026-12-03"
    assert [t["todo_id"] for t in data["todos"]] == [pill, dentist, untimed]
    assert data["todos"][0] == {
        "todo_id": pill, "kind": "medication", "title": "혈압약", "occurrence_date": "2026-12-03",
        "time": None, "time_hint": "morning", "repeat": {"freq": "daily", "weekdays": None},
        "at": "2026-12-03T07:30:00+09:00",  # time_hint는 그 사람의 기본 시각으로
        "completed": False, "completed_at": None,
    }
    assert (data["todos"][1]["time"], data["todos"][1]["repeat"]) == ("15:30", None)
    assert data["todos"][2]["at"] is None


def test_날짜를_주면_그날_회차(client):
    add(client, title="월요일만", date=None, time="11:00", repeat={"freq": "weekly", "weekdays": ["MON"]})
    add(client, title="내일 일", date="2026-12-04", time="09:00")
    assert [t["title"] for t in todos(client, "2026-12-07")["todos"]] == ["월요일만"]
    assert [t["title"] for t in todos(client, "2026-12-04")["todos"]] == ["내일 일"]
    assert todos(client, "2026-12-02")["todos"] == []  # 반복은 시작일 전에는 없음


def test_끝내면_201_두_번이면_처음_기록_그대로(client, clock):
    t = add(client, kind="medication", title="혈압약", time="11:00")
    clock.set(2026, 12, 3, 11, 5, 30)
    first = done(client, t)
    assert first.status_code == 201
    assert first.json() == {"todo_id": t, "occurrence_date": "2026-12-03", "completed": True,
                            "completed_at": "2026-12-03T11:05:30+09:00", "source": "tap"}
    clock.set(2026, 12, 3, 11, 6)
    again = done(client, t, source="reminder_button")
    assert (again.status_code, again.json()) == (200, first.json())
    row = todos(client)["todos"][0]
    assert (row["completed"], row["completed_at"]) == (True, "2026-12-03T11:05:30+09:00")


def test_끝내면_그_회차의_안_보낸_알림은_취소(client, db):
    t = add(client, kind="medication", title="혈압약", date=None, time="21:00", repeat={"freq": "daily"})
    tid = int(t[2:])
    db.execute(
        """INSERT INTO reminders (todo_id, occurrence_date, scheduled_at, kind, status) VALUES
           (%s, '2026-12-03', '2026-12-03T21:00+09:00', 'due', 'scheduled'),
           (%s, '2026-12-03', '2026-12-03T21:10+09:00', 'repeat', 'scheduled'),
           (%s, '2026-12-04', '2026-12-04T21:00+09:00', 'due', 'scheduled')""",
        (tid, tid, tid),
    )
    done(client, t)
    rows = db.execute("SELECT occurrence_date::text, kind, status FROM reminders ORDER BY id").fetchall()
    assert rows == [("2026-12-03", "due", "canceled"), ("2026-12-03", "repeat", "canceled"),
                    ("2026-12-04", "due", "scheduled")]  # 내일 회차는 그대로


def test_되돌리기(client):
    t = add(client, title="관리비 내기")
    done(client, t)
    res = client.delete(f"/senior/todos/{t}/completions/2026-12-03", params={"user_id": "u_123"})
    assert res.status_code == 200
    assert res.json() == {"todo_id": t, "occurrence_date": "2026-12-03", "completed": False, "completed_at": None}
    assert todos(client)["todos"][0]["completed"] is False
    # 기록이 없어도 200, 다시 끝내면 새로 201
    assert client.delete(f"/senior/todos/{t}/completions/2026-12-03", params={"user_id": "u_123"}).status_code == 200
    assert done(client, t).status_code == 201


def test_끝냄_오류(client, db):
    t = add(client, title="관리비 내기")
    tomorrow = add(client, title="내일 일", date="2026-12-04")
    db.execute("INSERT INTO users (role, name) VALUES ('senior', '이순자')")
    other = f"u_{db.execute('SELECT max(id) FROM users').fetchone()[0]}"

    assert error(done(client, tomorrow, date="2026-12-04")) == (400, "INVALID_DATE")  # 오늘 회차만
    assert error(done(client, tomorrow)) == (400, "INVALID_DATE")  # 오늘 회차가 없음
    assert error(done(client, t, user=other)) == (404, "TODO_NOT_FOUND")  # 남의 할 일은 "없음"
    assert error(done(client, "t_99999")) == (404, "TODO_NOT_FOUND")
    assert error(done(client, "u_123")) == (404, "TODO_NOT_FOUND")
    assert error(done(client, t, source="voice")) == (400, "INVALID_REQUEST")
    assert error(done(client, t, request_id="x")) == (400, "INVALID_REQUEST")
    assert error(done(client, t, user="u_999")) == (404, "USER_NOT_FOUND")
    res = client.delete(f"/senior/todos/{t}/completions/2026-12-02", params={"user_id": "u_123"})
    assert error(res) == (400, "INVALID_DATE")


def test_목록_오류(client):
    assert error(client.get("/senior/todos", params={"user_id": "u_999"})) == (404, "USER_NOT_FOUND")
    assert error(client.get("/senior/todos")) == (400, "INVALID_REQUEST")
    assert error(client.get("/senior/todos", params={"user_id": "u_123", "date": "12/03"})) == (400, "INVALID_REQUEST")


def test_사용자_시간대의_오늘(client, db, clock):
    # 한국 12/3 10:00 = 로스앤젤레스 12/2 17:00
    db.execute("UPDATE users SET timezone = 'America/Los_Angeles' WHERE id = 123")
    t = add(client, title="저녁 산책", date="2026-12-02", time="19:00")
    data = todos(client)
    assert data["date"] == "2026-12-02"
    assert data["todos"][0]["at"] == "2026-12-02T19:00:00-08:00"
    assert done(client, t, date="2026-12-02").status_code == 201


def test_배포_모드에서는_앱_API를_막음(db, db_url, clock):
    # 로그인(#4) 전에는 user_id를 믿을 수 없어서
    with make_client(db_url, clock, dev=False) as c:
        assert error(c.get("/senior/todos", params={"user_id": "u_123"})) == (401, "UNAUTHORIZED")
        assert c.get("/health").json() == {"ok": True}


def test_없는_경로는_명세_에러_형식(client):
    assert error(client.get("/nope")) == (404, "NOT_FOUND")
