"""같은 할 일 기준 (명세 1 "같은 할 일로 보는 기준", #92). 지금 시각은 2026-12-03 목요일 오전 10시.

반복은 시작일을 보지 않고, 끝나지 않은 반복끼리만 비교. 한 번짜리와 반복은 서로 비교하지 않음.
"""

import uuid

from conftest import SERVER_KEY

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}
PILL = {"kind": "medication", "title": "혈압약", "date": None, "time": None, "time_hint": "morning",
        "repeat": {"freq": "daily"}}


def voice(client, **over):
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "appointment", "title": "치과 예약",
         "date": "2026-12-04", "time": "15:30", "time_hint": None, "repeat": None,
         "original_text": "혈압약 매일 아침 먹어요", "source": {"conversation_id": "c_1"}, **over}
    return client.post("/todos", json=b, headers=AUTH)


def created(res):
    assert res.status_code == 201, res.text
    return res.json()["todo_id"]


def dup_of(res):
    assert (res.status_code, res.json()["error"]["code"]) == (409, "DUPLICATE_TODO"), res.text
    return res.json()["error"]["existing_todo_id"]


def patch(client, todo_id, **fields):
    return client.patch(f"/senior/todos/{todo_id}", json={"user_id": "u_123", **fields})


def test_반복은_다른_날_또_말해도_같은_할_일(client, clock):
    first = created(voice(client, **PILL))
    clock.set(2026, 12, 4, 9, 0)  # 다음 날 같은 말 → 시작일은 달라도 같은 할 일
    assert dup_of(voice(client, **PILL)) == first


def test_반복은_시작일을_정해_보내도_같은_할_일(client):
    first = created(voice(client, **{**PILL, "date": "2026-12-10"}))
    assert dup_of(voice(client, **{**PILL, "date": "2026-12-20"})) == first


def test_매주는_요일이_같아야_같은_할_일(client):
    b = {"title": "노래교실", "date": None, "time": "14:00"}
    first = created(voice(client, **b, repeat={"freq": "weekly", "weekdays": ["MON", "THU"]}))
    assert dup_of(voice(client, **b, repeat={"freq": "weekly", "weekdays": ["THU", "MON"]})) == first  # 순서 무시
    created(voice(client, **b, repeat={"freq": "weekly", "weekdays": ["MON"]}))
    created(voice(client, **b, repeat={"freq": "daily"}))


def test_시각_제목이_다르면_다른_반복(client):
    created(voice(client, **PILL))
    created(voice(client, **{**PILL, "time_hint": None, "time": "08:00"}))  # morning과 "08:00"은 다름
    created(voice(client, **{**PILL, "title": "당뇨약"}))


def test_끝난_반복과_지운_반복은_비교하지_않음(client, db):
    ended = created(voice(client, **PILL))
    db.execute("UPDATE todos SET repeat_until = '2026-12-02' WHERE id = %s", (int(ended[2:]),))
    again = created(voice(client, **PILL))
    assert client.delete(f"/senior/todos/{again}", params={"user_id": "u_123"}).status_code == 200
    created(voice(client, **PILL))


def test_오늘_끝나는_반복은_아직_안_끝남(client, db):
    first = created(voice(client, **PILL))
    db.execute("UPDATE todos SET repeat_until = '2026-12-03' WHERE id = %s", (int(first[2:]),))
    assert dup_of(voice(client, **PILL)) == first


def test_한_번짜리와_반복은_따로(client):
    # 같은 날·시각·제목이어도 "내일만 한 번 더"는 등록됨
    created(voice(client, **{**PILL, "date": "2026-12-04"}))
    created(voice(client, **{**PILL, "date": "2026-12-04", "repeat": None}))


def test_한_번짜리는_지금과_같음(client):
    first = created(voice(client))
    assert dup_of(voice(client, title=" 치과 예약 ")) == first
    created(voice(client, date="2026-12-05"))


def test_고치기로_다른_반복과_같아지면_409(client):
    first = created(voice(client, **PILL))
    second = created(voice(client, **{**PILL, "time_hint": "evening"}))
    assert dup_of(patch(client, second, time_hint="morning")) == first


def test_한_번짜리를_반복으로_고쳐도_같은_기준(client):
    first = created(voice(client, **PILL))
    once = created(voice(client, **{**PILL, "date": "2026-12-04", "repeat": None}))
    assert dup_of(patch(client, once, repeat={"freq": "daily"})) == first


def test_종류만_고치면_예전에_겹쳐_있던_반복도_그대로(client, db):
    # 이 기준 전에 다른 날 등록돼 겹친 반복. 일정·제목을 안 바꾸면 막지 않음
    first = created(voice(client, **PILL))
    db.execute(
        "INSERT INTO todos (user_id, kind, title, date, time_hint, repeat_freq, source_type) "
        "VALUES (123, 'medication', '혈압약', '2026-12-01', 'morning', 'daily', 'voice')"
    )
    older = db.execute("SELECT id FROM todos WHERE date = '2026-12-01'").fetchone()[0]
    res = patch(client, f"t_{older}", kind="task")
    assert res.status_code == 200, res.text
    # 시각을 바꿨다가 다시 아침으로 오면 그때는 겹침
    assert patch(client, f"t_{older}", time_hint="evening").status_code == 200
    assert dup_of(patch(client, f"t_{older}", time_hint="morning")) == first


def test_같은_request_id_재전송이_잠금을_기다리는_사이_첫_요청이_들어가면_200(client, db):
    # A가 시간 초과로 같은 request_id를 다시 보냄. 재전송은 request_id를 못 찾은 채 반복 잠금에서 기다리고,
    # 그사이 첫 요청이 커밋됨 → 잠금을 얻은 재전송이 첫 요청의 할 일을 "같은 반복"으로 보면 안 됨 (#107 A 재리뷰)
    import threading
    import time

    rid = str(uuid.uuid4())
    result = {}
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('todos_dup', 123))")
        t = threading.Thread(target=lambda: result.update(res=voice(client, **PILL, request_id=rid)))
        t.start()
        for _ in range(100):  # 재전송이 잠금에서 기다릴 때까지
            if db.execute("SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND NOT granted").fetchone():
                break
            time.sleep(0.05)
        else:
            raise AssertionError("재전송이 잠금에서 기다리지 않음")
        # 첫 요청이 같은 트랜잭션 안에서 할 일을 넣고 커밋하는 것과 같음
        first = db.execute(
            "INSERT INTO todos (user_id, kind, title, date, time_hint, repeat_freq, source_type, request_id,"
            " created_at) VALUES (123, 'medication', '혈압약', '2026-12-03', 'morning', 'daily', 'voice', %s,"
            " '2026-12-03T10:00+09:00')"
            " RETURNING id", (rid,)).fetchone()[0]
    t.join(10)
    res = result["res"]
    assert res.status_code == 200, res.text
    assert res.json()["todo_id"] == f"t_{first}"
