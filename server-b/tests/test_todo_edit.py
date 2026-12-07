"""어르신 앱 할 일 상세(T2)·손으로 추가(T3)·고치기(T3)·지우기(T4). 지금 시각은 2026-12-03 목요일 오전 10시."""

import uuid

import pytest

from conftest import SERVER_KEY, make_client

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}


def voice(client, **over):
    """A가 말로 등록 (명세 1)."""
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "appointment", "title": "치과 예약",
         "date": "2026-12-04", "time": "15:30", "time_hint": None, "repeat": None,
         "original_text": "내일 오후 세 시 반에 치과 예약 있어요", "source": {"conversation_id": "c_1"}, **over}
    res = client.post("/todos", json=b, headers=AUTH)
    assert res.status_code == 201, res.text
    return res.json()["todo_id"]


def manual(client, **over):
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "task", "title": "관리비 내기",
         "date": "2026-12-05", **over}
    return client.post("/senior/todos", json=b)


def detail(client, todo_id, user="u_123"):
    return client.get(f"/senior/todos/{todo_id}", params={"user_id": user})


def ok(res, status=200):
    assert res.status_code == status, res.text
    return res.json()


def patch(client, todo_id, user="u_123", **fields):
    return client.patch(f"/senior/todos/{todo_id}", json={"user_id": user, **fields})


def delete(client, todo_id, user="u_123"):
    return client.delete(f"/senior/todos/{todo_id}", params={"user_id": user})


def done(client, todo_id, date="2026-12-03"):
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "occurrence_date": date, "source": "tap"}
    return ok(client.post(f"/senior/todos/{todo_id}/completions", json=b), 201)


def error(res):
    return res.status_code, res.json()["error"]["code"]


def num(todo_id):
    return int(todo_id.removeprefix("t_"))


def add_reminder(db, todo_id, occurrence, at, status="scheduled"):
    db.execute(
        "INSERT INTO reminders (todo_id, occurrence_date, scheduled_at, status) VALUES (%s, %s, %s, %s)",
        (num(todo_id), occurrence, at, status),
    )


def reminder_statuses(db, todo_id):
    rows = db.execute("SELECT status FROM reminders WHERE todo_id = %s ORDER BY id", (num(todo_id),)).fetchall()
    return [r[0] for r in rows]


def reminder_rows(db, todo_id):
    """(예정 시각 HH:MM, 종류, 상태). 시각은 서울 시각으로."""
    rows = db.execute(
        "SELECT to_char(scheduled_at AT TIME ZONE 'Asia/Seoul', 'MM-DD HH24:MI'), kind, status FROM reminders"
        " WHERE todo_id = %s ORDER BY id", (num(todo_id),)).fetchall()
    return [tuple(r) for r in rows]


def other_senior(db):
    db.execute("INSERT INTO users (id, role, name, timezone) OVERRIDING SYSTEM VALUE VALUES "
               "(124, 'senior', '이순자', 'Asia/Seoul')")


# ─── 상세 (T2) ──────────────────────────────────


def test_말로_등록한_한_번짜리_상세(client):
    tid = voice(client)
    assert ok(detail(client, tid)) == {
        "todo_id": tid, "kind": "appointment", "title": "치과 예약", "date": "2026-12-04",
        "time": "15:30", "time_hint": None, "repeat": None, "source_type": "voice",
        "clock": "15:30", "next_at": "2026-12-04T15:30:00+09:00",
        "reminder": False,  # 폰에 보내는 발송기가 아직 없음
        "today": None,  # 내일 일이라 오늘 회차 없음
        "week": None,  # 반복만
        "spoken": {"original_text": "내일 오후 세 시 반에 치과 예약 있어요", "said_on": "2026-12-03"},
    }


def test_반복_약_상세_오늘_끝냄과_이번_주(client, db):
    db.execute("UPDATE user_preferences SET morning_time = '07:30' WHERE user_id = 123")
    tid = voice(client, kind="medication", title="혈압약", date=None, time=None, time_hint="morning",
                repeat={"freq": "daily"}, original_text="혈압약은 매일 아침 먹어야 해요")
    db.execute("UPDATE todos SET date = '2026-11-30' WHERE id = %s", (num(tid),))  # 월요일부터 드시던 약
    db.execute("INSERT INTO todo_completions (todo_id, occurrence_date, source) VALUES (%s, '2026-11-30', 'tap'), "
               "(%s, '2026-12-01', 'tap')", (num(tid), num(tid)))
    done(client, tid)

    d = ok(detail(client, tid))
    assert (d["clock"], d["date"], d["repeat"]) == ("07:30", "2026-11-30", {"freq": "daily", "weekdays": None})
    assert d["today"] == {"occurrence_date": "2026-12-03", "at": "2026-12-03T07:30:00+09:00",
                          "completed": True, "completed_at": "2026-12-03T10:00:00+09:00"}
    assert d["next_at"] == "2026-12-04T07:30:00+09:00"  # 오늘 회차는 끝내서 내일
    assert [(w["date"], w["occurs"], w["completed"]) for w in d["week"]] == [
        ("2026-11-30", True, True), ("2026-12-01", True, True), ("2026-12-02", True, False),  # 수요일은 · (앱)
        ("2026-12-03", True, True), ("2026-12-04", True, False), ("2026-12-05", True, False),
        ("2026-12-06", True, False),
    ]


def test_매주_반복은_그_요일만_회차(client):
    tid = voice(client, kind="medication", title="골다공증약", date=None, time="09:00",
                repeat={"freq": "weekly", "weekdays": ["MON", "THU"]})
    d = ok(detail(client, tid))
    # 오늘(목) 시작. 월요일은 시작 전이라 회차 없음, 오늘 9시는 지나서 다음은 월요일
    assert [w["occurs"] for w in d["week"]] == [False, False, False, True, False, False, False]
    assert d["today"]["completed"] is False
    assert d["next_at"] == "2026-12-07T09:00:00+09:00"


def test_손으로_추가한_것과_시각_미정은_근거_발화와_알림이_없음(client):
    tid = ok(manual(client), 201)["todo_id"]
    d = ok(detail(client, tid))
    assert (d["source_type"], d["spoken"], d["clock"], d["next_at"]) == ("manual", None, None, None)


def test_지난_한_번짜리는_다음_알림이_없음(client, clock):
    tid = voice(client, date="2026-12-03", time="11:00")
    clock.set(2026, 12, 3, 12, 0)
    d = ok(detail(client, tid))
    assert d["next_at"] is None
    assert d["today"]["at"] == "2026-12-03T11:00:00+09:00"


def test_상세_없는_할_일(client, db):
    other_senior(db)
    tid = voice(client)
    assert error(detail(client, tid, user="u_124")) == (404, "TODO_NOT_FOUND")  # 남의 것도 "없음"
    assert error(detail(client, "t_999")) == (404, "TODO_NOT_FOUND")
    assert error(detail(client, "x_1")) == (404, "TODO_NOT_FOUND")
    assert error(client.get(f"/senior/todos/{tid}")) == (400, "INVALID_REQUEST")  # user_id 없음


# ─── 손으로 추가 (T3) ────────────────────────────


def test_손으로_추가(client, db):
    res = manual(client, kind="appointment", title=" 은행 ", time="10:30")
    assert ok(res, 201) == {"todo_id": res.json()["todo_id"], "title": "은행",
                            "next_at": "2026-12-05T10:30:00+09:00", "reminder": False}  # 폰에 보내는 발송기가 아직 없음
    row = db.execute("SELECT source_type, original_text, conversation_id FROM todos").fetchone()
    assert row == ("manual", None, None)
    assert [t["title"] for t in ok(client.get("/senior/todos", params={"user_id": "u_123",
                                                                        "date": "2026-12-05"}))["todos"]] == ["은행"]


def test_손으로_추가는_근거_발화를_받아도_남기지_않음(client, db):
    ok(manual(client, original_text="몰래 넣은 말", source={"conversation_id": "c_9"}), 201)
    assert db.execute("SELECT original_text, conversation_id FROM todos").fetchone() == (None, None)


def test_손으로_추가_반복은_오늘부터(client):
    res = ok(manual(client, kind="medication", title="혈압약", date=None, time_hint="bedtime",
                    repeat={"freq": "daily"}), 201)
    assert res["next_at"] == "2026-12-03T21:00:00+09:00"
    assert ok(detail(client, res["todo_id"]))["date"] == "2026-12-03"


def test_손으로_추가_같은_request_id는_처음_결과(client, db):
    rid = str(uuid.uuid4())
    first = ok(manual(client, request_id=rid), 201)
    assert ok(manual(client, request_id=rid), 200) == first
    assert db.execute("SELECT count(*) FROM todos").fetchone()[0] == 1


def test_손으로_추가_검사는_명세_1과_같음(client):
    existing = voice(client)
    res = manual(client, kind="appointment", title="치과 예약", date="2026-12-04", time="15:30")
    assert error(res) == (409, "DUPLICATE_TODO")
    assert res.json()["error"]["existing_todo_id"] == existing
    assert error(manual(client, title=" ")) == (400, "MISSING_TITLE")
    assert error(manual(client, date="2026-12-02")) == (400, "INVALID_DATE")
    assert error(manual(client, date="2026-12-03", time="09:00")) == (400, "INVALID_DATE")
    assert error(manual(client, date=None)) == (400, "MISSING_SCHEDULE")
    assert error(manual(client, request_id="abc")) == (400, "INVALID_REQUEST")
    assert error(manual(client, kind="meeting")) == (400, "INVALID_REQUEST")


# ─── 고치기 (T3) ────────────────────────────────


def test_시각_고치기_뒤_안_보낸_알림_취소(client, db):
    tid = voice(client)  # 내일 15:30 정한 시각 줄이 생김
    add_reminder(db, tid, "2026-12-03", "2026-12-03T09:00:00+09:00", status="sent")
    d = ok(patch(client, tid, time="16:00"))
    assert (d["time"], d["clock"], d["next_at"]) == ("16:00", "16:00", "2026-12-04T16:00:00+09:00")
    assert d["spoken"]["original_text"] == "내일 오후 세 시 반에 치과 예약 있어요"  # 말한 것은 그대로
    assert reminder_rows(db, tid) == [("12-04 15:30", "due", "canceled"), ("12-03 09:00", "due", "sent"),  # 보낸 줄은 그대로
                                      ("12-04 16:00", "due", "scheduled")]  # 새 시각으로 다시 예약
    assert db.execute("SELECT updated_at = '2026-12-03T10:00:00+09:00' FROM todos").fetchone()[0]


def test_제목만_고치면_알림은_그대로이고_지난_시각이어도_됨(client, db, clock):
    tid = voice(client, date="2026-12-03", time="11:00")  # 오늘 11:00 줄이 생김
    clock.set(2026, 12, 3, 12, 0)
    d = ok(patch(client, tid, title="치과 (임플란트)", kind="task"))
    assert (d["title"], d["kind"]) == ("치과 (임플란트)", "task")
    assert reminder_statuses(db, tid) == ["scheduled"]


def test_time과_time_hint는_한_묶음(client):
    tid = voice(client)
    d = ok(patch(client, tid, time_hint="evening"))
    assert (d["time"], d["time_hint"], d["clock"]) == (None, "evening", "18:00")
    d = ok(patch(client, tid, time="09:00"))
    assert (d["time"], d["time_hint"]) == ("09:00", None)
    d = ok(patch(client, tid, time=None, time_hint=None))  # 시간 안 정함
    assert (d["clock"], d["next_at"]) == (None, None)


def test_시각_미정_할_일에_시간_정하기(client):
    tid = ok(manual(client), 201)["todo_id"]
    d = ok(patch(client, tid, time="14:00"))
    assert d["next_at"] == "2026-12-05T14:00:00+09:00"


def test_반복_시각을_고쳐도_시작일과_지난_기록은_그대로(client, db):
    tid = voice(client, kind="medication", title="혈압약", date=None, time="08:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET date = '2026-11-30' WHERE id = %s", (num(tid),))
    db.execute("INSERT INTO todo_completions (todo_id, occurrence_date, source) VALUES (%s, '2026-12-01', 'tap')",
               (num(tid),))
    d = ok(patch(client, tid, time="09:00"))  # 지난 시작일이어도 INVALID_DATE 아님
    assert (d["date"], d["clock"], d["next_at"]) == ("2026-11-30", "09:00", "2026-12-04T09:00:00+09:00")
    assert d["week"][1] == {"date": "2026-12-01", "occurs": True, "completed": True}


def test_반복_시각을_고쳐도_종료일은_그대로이고_반복을_끌_때만_지움(client, db):
    tid = voice(client, kind="medication", title="혈압약", date=None, time="08:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET repeat_until = '2026-12-10' WHERE id = %s", (num(tid),))

    def until():
        return db.execute("SELECT repeat_until::text FROM todos WHERE id = %s", (num(tid),)).fetchone()[0]

    ok(patch(client, tid, time="09:00"))
    assert until() == "2026-12-10"
    ok(patch(client, tid, repeat={"freq": "weekly", "weekdays": ["MON", "THU"]}, date="2026-12-04"))
    assert until() == "2026-12-10"
    ok(patch(client, tid, repeat=None, date="2026-12-05"))
    assert until() is None


def test_편집_폼이_안_바꾼_지난_날짜를_같이_보내도_됨(client, db, clock):
    rep = voice(client, kind="medication", title="혈압약", date=None, time="08:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET date = '2026-11-30' WHERE id = %s", (num(rep),))
    d = ok(patch(client, rep, date="2026-11-30", title="혈압약 (아침)"))
    assert (d["date"], d["title"]) == ("2026-11-30", "혈압약 (아침)")
    d = ok(patch(client, rep, date="2026-11-30", time="09:00", repeat={"freq": "daily"}))  # 시각만 바뀜
    assert (d["date"], d["clock"]) == ("2026-11-30", "09:00")

    once = voice(client, date="2026-12-03", time="11:00")
    clock.set(2026, 12, 3, 12, 0)  # 오늘 11시는 지남. 폼은 모든 칸을 그대로 보내고 제목만 바꿈
    d = ok(patch(client, once, kind="appointment", title="치과 (스케일링)", date="2026-12-03", time="11:00",
                 time_hint=None, repeat=None))
    assert d["title"] == "치과 (스케일링)"


def test_한_번짜리를_반복으로_바꿀_때_지난_날짜를_그대로_보내면_오늘부터(client, db):
    tid = voice(client, kind="medication", title="감기약", date="2026-12-04", time="20:00")
    db.execute("UPDATE todos SET date = '2026-12-01' WHERE id = %s", (num(tid),))
    d = ok(patch(client, tid, date="2026-12-01", repeat={"freq": "daily"}))
    assert d["date"] == "2026-12-03"  # 지난 12/1·12/2 회차가 생기지 않게


def test_요일을_바꾸면_회차가_없어진_날의_예전_기록은_끝냄으로_안_보임(client, db):
    tid = voice(client, kind="medication", title="골다공증약", date=None, time="09:00",
                repeat={"freq": "weekly", "weekdays": ["MON", "THU"]})
    db.execute("UPDATE todos SET date = '2026-11-30' WHERE id = %s", (num(tid),))
    db.execute("INSERT INTO todo_completions (todo_id, occurrence_date, source) VALUES (%s, '2026-11-30', 'tap')",
               (num(tid),))
    d = ok(patch(client, tid, repeat={"freq": "weekly", "weekdays": ["TUE", "THU"]}))
    # 새 요일은 오늘(12/03 목)부터: 원래 할 날이 아니던 지난 화요일에 "안 함"이 찍히지 않음 (#89 A 재리뷰)
    assert d["date"] == "2026-12-03"
    assert d["week"][0] == {"date": "2026-11-30", "occurs": False, "completed": False}
    assert d["week"][1] == {"date": "2026-12-01", "occurs": False, "completed": False}
    assert d["week"][3] == {"date": "2026-12-03", "occurs": True, "completed": False}
    assert db.execute("SELECT count(*) FROM todo_completions").fetchone()[0] == 1  # 기록은 지우지 않음


def test_반복_요일_고치기(client):
    tid = voice(client, kind="medication", title="골다공증약", date=None, time="09:00",
                repeat={"freq": "weekly", "weekdays": ["MON"]})
    d = ok(patch(client, tid, repeat={"freq": "weekly", "weekdays": ["FRI", "TUE", "FRI"]}))
    assert d["repeat"] == {"freq": "weekly", "weekdays": ["TUE", "FRI"]}
    assert d["next_at"] == "2026-12-04T09:00:00+09:00"


def test_한_번짜리를_반복으로_바꾸면_오늘_이후부터(client):
    future = voice(client, kind="medication", title="감기약", date="2026-12-05", time="20:00")
    assert ok(patch(client, future, repeat={"freq": "daily"}))["date"] == "2026-12-05"
    past = voice(client, kind="medication", title="비타민", date="2026-12-03", time="11:00")
    d = ok(patch(client, past, repeat={"freq": "daily"}, time="09:00"))
    assert (d["date"], d["next_at"]) == ("2026-12-03", "2026-12-04T09:00:00+09:00")


def test_반복을_한_번짜리로_바꿀_때는_날짜가_필요할_수_있음(client, db):
    tid = voice(client, kind="medication", title="혈압약", date=None, time="08:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET date = '2026-11-30' WHERE id = %s", (num(tid),))
    assert error(patch(client, tid, repeat=None)) == (400, "INVALID_DATE")  # 시작일(지난 날)이 그날이 되어서
    d = ok(patch(client, tid, repeat=None, date="2026-12-04"))
    assert (d["repeat"], d["week"], d["date"]) == (None, None, "2026-12-04")


def test_고치기_지난_날짜와_시각은_INVALID_DATE(client, db):
    tid = voice(client)
    assert error(patch(client, tid, date="2026-12-02")) == (400, "INVALID_DATE")
    assert error(patch(client, tid, date="2026-12-03", time="09:00")) == (400, "INVALID_DATE")
    rep = voice(client, kind="medication", title="혈압약", date=None, time="08:00", repeat={"freq": "daily"})
    assert error(patch(client, rep, date="2026-12-01")) == (400, "INVALID_DATE")
    assert ok(detail(client, tid))["time"] == "15:30"  # 아무것도 안 바뀜


def test_고치기로_같은_할_일이_되면_409(client):
    first = voice(client)
    second = voice(client, time="17:00")
    res = patch(client, second, time="15:30")
    assert error(res) == (409, "DUPLICATE_TODO")
    assert res.json()["error"]["existing_todo_id"] == first
    assert ok(detail(client, second))["time"] == "17:00"


def test_고치기_형식_오류(client, db):
    other_senior(db)
    tid = voice(client)
    assert error(patch(client, tid)) == (400, "INVALID_REQUEST")  # 바꿀 값이 없음
    assert error(patch(client, tid, date=None)) == (400, "INVALID_REQUEST")
    assert error(patch(client, tid, time="09:00", time_hint="morning")) == (400, "INVALID_REQUEST")
    assert error(patch(client, tid, time="9:00")) == (400, "INVALID_REQUEST")
    assert error(patch(client, tid, kind="meeting")) == (400, "INVALID_REQUEST")
    assert error(patch(client, tid, repeat={"freq": "weekly"})) == (400, "INVALID_REQUEST")
    assert error(patch(client, tid, title="")) == (400, "MISSING_TITLE")
    assert error(patch(client, tid, user="u_124", title="남의 것")) == (404, "TODO_NOT_FOUND")
    assert error(client.patch(f"/senior/todos/{tid}", json=["x"])) == (400, "INVALID_REQUEST")


@pytest.mark.parametrize("fields", [
    {"kind": ["task"]}, {"kind": {"x": 1}},
    {"time_hint": ["morning"]}, {"time_hint": {"x": 1}},
    {"time": ["09:00"]}, {"date": ["2026-12-05"]},
    {"repeat": {"freq": ["daily"]}}, {"repeat": {"freq": {"x": 1}}}, {"repeat": ["daily"]},
    {"repeat": {"freq": "weekly", "weekdays": [["MON"]]}}, {"repeat": {"freq": "weekly", "weekdays": [{"x": 1}]}},
])
def test_문자열_칸에_배열이나_객체가_오면_500이_아니라_400(client, fields):
    tid = voice(client)
    assert error(patch(client, tid, **fields)) == (400, "INVALID_REQUEST")
    assert error(manual(client, **fields)) == (400, "INVALID_REQUEST")  # 손으로 추가도 같은 검사
    assert error(patch(client, tid, title=["x"])) == (400, "MISSING_TITLE")


# ─── 지우기 (T4) ────────────────────────────────


def test_지우기(client, db):
    tid = voice(client, kind="medication", title="혈압약", date=None, time="08:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET date = '2026-12-01' WHERE id = %s", (num(tid),))
    db.execute("INSERT INTO todo_completions (todo_id, occurrence_date, source) VALUES (%s, '2026-12-01', 'tap')",
               (num(tid),))
    assert reminder_statuses(db, tid) == ["scheduled"]  # 내일 08:00 (오늘 08:00은 이미 지나서 없음)

    assert ok(delete(client, tid)) == {"todo_id": tid, "deleted": True}
    assert ok(client.get("/senior/todos", params={"user_id": "u_123"}))["todos"] == []
    assert error(detail(client, tid)) == (404, "TODO_NOT_FOUND")
    assert reminder_statuses(db, tid) == ["canceled"]
    assert db.execute("SELECT count(*) FROM todo_completions").fetchone()[0] == 1  # 지난 기록은 남음
    assert ok(delete(client, tid)) == {"todo_id": tid, "deleted": True}  # 다시 보내도 200


def test_지운_뒤_같은_할_일을_다시_등록할_수_있음(client):
    tid = voice(client)
    ok(delete(client, tid))
    assert voice(client) != tid


def test_지우기_없는_할_일(client, db):
    other_senior(db)
    tid = voice(client)
    assert error(delete(client, tid, user="u_124")) == (404, "TODO_NOT_FOUND")
    assert error(delete(client, "t_999")) == (404, "TODO_NOT_FOUND")
    assert ok(detail(client, tid))["todo_id"] == tid  # 남이 못 지움


# ─── 배포 모드 ──────────────────────────────────


@pytest.mark.parametrize("call", ["detail", "add", "patch", "delete"])
def test_로그인_전에는_배포에서_앱_API를_막음(db, db_url, clock, call):
    with make_client(db_url, clock, dev=False) as prod:
        res = {
            "detail": lambda: detail(prod, "t_1"),
            "add": lambda: manual(prod),
            "patch": lambda: patch(prod, "t_1", title="x"),
            "delete": lambda: delete(prod, "t_1"),
        }[call]()
    assert error(res) == (401, "UNAUTHORIZED")


def test_매일을_매주로_바꾸면_오늘부터(client, db):
    tid = voice(client, kind="medication", title="혈압약", date=None, time="09:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET date = '2026-11-30' WHERE id = %s", (num(tid),))
    d = ok(patch(client, tid, repeat={"freq": "weekly", "weekdays": ["MON", "TUE"]}))
    assert d["date"] == "2026-12-03"
    assert [w["occurs"] for w in d["week"][:2]] == [False, False]  # 지난 월·화에 "안 함"이 안 찍힘


def test_요일을_안_바꾸고_시각만_고치면_시작일은_그대로(client, db):
    tid = voice(client, kind="medication", title="혈압약", date=None, time="09:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET date = '2026-11-30' WHERE id = %s", (num(tid),))
    assert ok(patch(client, tid, time="08:00"))["date"] == "2026-11-30"


def test_반복이_끝나는_날보다_뒤에_시작하면_400(client, db):
    tid = voice(client, kind="medication", title="혈압약", date=None, time="09:00", repeat={"freq": "daily"})
    db.execute("UPDATE todos SET repeat_until = '2026-12-10' WHERE id = %s", (num(tid),))
    res = patch(client, tid, date="2026-12-15")
    assert (res.status_code, res.json()["error"]["code"]) == (400, "INVALID_DATE")
    assert ok(patch(client, tid, date="2026-12-10"))["date"] == "2026-12-10"  # 끝나는 날 당일은 됨


def test_이미_끝난_반복의_일정을_바꾸면_409_REPEAT_ENDED(client, db):
    # 12/05에 끝난 매주 월·목. 날짜를 안 보냈으니 "지난 날짜"(INVALID_DATE)가 아님 (#89 A 재리뷰 2)
    tid = voice(client, kind="medication", title="혈압약", date=None, time="09:00",
                repeat={"freq": "weekly", "weekdays": ["MON", "THU"]})
    db.execute("UPDATE todos SET date = '2026-11-24', repeat_until = '2026-12-02' WHERE id = %s", (num(tid),))
    assert error(patch(client, tid, repeat={"freq": "weekly", "weekdays": ["TUE"]})) == (409, "REPEAT_ENDED")
    assert ok(patch(client, tid, title="고혈압약"))["title"] == "고혈압약"  # 일정이 아니면 고칠 수 있음
