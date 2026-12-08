"""할 일 알림 (#47): 알림 줄 예약, 보내는 스레드 한 차례(run_once), T6 버튼 API. 지금 시각은 2026-12-03 목요일 오전 10시."""

import uuid
from datetime import datetime, time

import psycopg
import pytest

from conftest import KST, SERVER_KEY, make_client
from connect import config as config_module
from connect import notifier as notifier_module
from connect import reminders as reminders_module
from connect.notifier import Notifier, Push, SendResult
from connect.speech import korean_time, reminder_message, subject_particle

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}


class FakeSender:
    def __init__(self, needs_tokens=False, fail=None, boom=False):
        self.needs_tokens = needs_tokens
        self.fail = fail
        self.boom = boom
        self.pushes: list[Push] = []

    def send(self, push):
        if self.boom:
            raise ConnectionError("expo down")
        self.pushes.append(push)
        return SendResult(ok=False, error_code=self.fail) if self.fail else SendResult(ok=True, provider_message_id="x1")


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def notifier(db, db_url, sender):
    return Notifier(db_url, sender)


def at(*args):
    return datetime(*args, tzinfo=KST)


def add(client, **over):
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "medication", "title": "혈압약",
         "date": None, "time": "21:00", "time_hint": None, "repeat": {"freq": "daily"},
         "original_text": "말", "source": {}, **over}
    res = client.post("/todos", json=b, headers=AUTH)
    assert res.status_code == 201, res.text
    return res.json()["todo_id"]


def num(ref):
    return int(ref.split("_")[1])


def rows(db, todo_id=None):
    """(MM-DD HH:MI, 종류, 상태)를 예정 시각 순으로."""
    sql = ("SELECT to_char(scheduled_at AT TIME ZONE 'Asia/Seoul', 'MM-DD HH24:MI'), kind, status FROM reminders"
           + (" WHERE todo_id = %s" if todo_id else "") + " ORDER BY scheduled_at, id")
    return [tuple(r) for r in db.execute(sql, (num(todo_id),) if todo_id else ()).fetchall()]


def reminder_id(db, todo_id, kind="due", occurrence="2026-12-03"):
    r = db.execute("SELECT id FROM reminders WHERE todo_id = %s AND kind = %s AND occurrence_date = %s"
                   " AND status <> 'canceled' ORDER BY id DESC", (num(todo_id), kind, occurrence)).fetchone()
    return f"r_{r[0]}"


def error(res):
    return res.status_code, res.json()["error"]["code"]


# ─── 알림 문구 ──────────────────────────────────


@pytest.mark.parametrize("hhmm, said", [
    ("00:00", "밤 12시"), ("00:05", "밤 12시 5분"), ("00:30", "밤 12시 반"), ("05:30", "새벽 5시 반"),
    ("08:00", "오전 8시"), ("12:00", "낮 12시"), ("12:30", "낮 12시 반"), ("15:30", "오후 3시 반"),
    ("21:05", "오후 9시 5분"),
])
def test_시각_읽는_법은_화면_문서_표와_같음(hhmm, said):
    assert korean_time(time.fromisoformat(hhmm)) == said


def test_알림_문구():
    assert reminder_message("medication", "혈압약", time(8), "morning", "due") == ("약 드실 시간이에요", "아침 (오전 8시) 혈압약")
    assert reminder_message("medication", "관절약", time(13), None, "due") == ("약 드실 시간이에요", "오후 1시 관절약")
    assert reminder_message("appointment", "치과 예약", time(15, 30), None, "due") == (
        "치과 예약", "오후 3시 반에 치과 예약이 있어요")
    assert reminder_message("appointment", "구청 회의", time(10), None, "due")[1] == "오전 10시에 구청 회의가 있어요"
    assert reminder_message("task", "은행 가기", time(14), None, "due") == ("은행 가기", "오후 2시 은행 가기, 잊지 마세요")
    assert reminder_message("medication", "혈압약", time(8), "morning", "repeat") == (
        "약 드실 시간이에요", "혈압약, 다시 알려 드려요")
    assert subject_particle("PT") == "이(가)"


# ─── 알림 줄 예약 ───────────────────────────────


def test_등록하면_오늘_내일_회차에_정한_시각_줄(client, db):
    db.execute("UPDATE user_preferences SET morning_time = '07:30' WHERE user_id = 123")
    evening = add(client)
    morning = add(client, title="아침약", time=None, time_hint="morning")  # 오늘 07:30은 지남
    add(client, title="수영", kind="task", time="09:00", repeat={"freq": "weekly", "weekdays": ["MON", "THU"]})
    add(client, title="모레 일", kind="task", date="2026-12-05", time="10:00", repeat=None)  # 오늘·내일만 미리
    add(client, title="시간 모름", kind="task", date="2026-12-04", time=None, repeat=None)
    assert rows(db) == [("12-03 21:00", "due", "scheduled"), ("12-04 07:30", "due", "scheduled"),
                        ("12-04 21:00", "due", "scheduled")]
    assert len(rows(db, evening)) == 2 and len(rows(db, morning)) == 1


def test_폰에_보내는_발송기가_없으면_reminder는_false(client, db):
    # 알림 줄은 만들지만 log·off는 폰에 안 보내서, A가 "알려 드릴게요"라고 하지 않게 (#90 A 재리뷰)
    res = client.post("/todos", headers=AUTH, json={
        "request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "task", "title": "할 일", "date": "2026-12-03",
        "time": "21:00", "time_hint": None, "repeat": None, "original_text": "말", "source": {}})
    assert res.status_code == 201 and res.json()["reminder"] is False
    assert len(rows(db, res.json()["todo_id"])) == 1


def test_등록_응답의_reminder는_실제로_예약됐는지(client, db, monkeypatch):
    monkeypatch.setattr(config_module, "DELIVERING", frozenset({"off"}))  # 폰에 보내는 발송기가 있다고 침
    def created(**over):
        b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "task", "title": "할 일",
             "date": "2026-12-03", "time": "21:00", "time_hint": None, "repeat": None,
             "original_text": "말", "source": {}, **over}
        res = client.post("/todos", json=b, headers=AUTH)
        assert res.status_code == 201, res.text
        return b, res.json()

    body, today = created()
    assert today["reminder"] is True and len(rows(db, today["todo_id"])) == 1
    assert created(title="다음 주", date="2026-12-10")[1]["reminder"] is True  # 줄은 스레드가 그날 앞두고 채움
    assert created(title="시간 모름", time=None)[1]["reminder"] is False
    # 손으로 추가도 같음
    manual = client.post("/senior/todos", json={"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "task",
                                                "title": "손으로", "date": "2026-12-04", "time": "09:00",
                                                "time_hint": None, "repeat": None})
    assert manual.status_code == 201, manual.text
    assert manual.json()["reminder"] is True and len(rows(db, manual.json()["todo_id"])) == 1
    # 알림 줄이 안 만들어졌으면 false (같은 request_id 재요청도 실제 줄을 봄)
    db.execute("DELETE FROM reminders WHERE todo_id = %s", (num(today["todo_id"]),))
    again = client.post("/todos", json=body, headers=AUTH)
    assert again.status_code == 200 and again.json()["reminder"] is False


def test_스레드가_날마다_다음_날_줄을_채움(client, db, notifier):
    tid = add(client)
    notifier.run_once(at(2026, 12, 4, 10, 0))
    assert rows(db, tid) == [("12-03 21:00", "due", "canceled"),  # 어제 것은 너무 늦어서 버림 (서버가 꺼져 있었던 셈)
                             ("12-04 21:00", "due", "scheduled"), ("12-05 21:00", "due", "scheduled")]
    assert Notifier(notifier.database_url, FakeSender()).run_once(at(2026, 12, 4, 10, 1))["planned"] == 0


def test_끝냄을_되돌리면_아직_안_울린_알림은_다시_예약(client, db):
    tid = add(client)
    body = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "occurrence_date": "2026-12-03", "source": "tap"}
    assert client.post(f"/senior/todos/{tid}/completions", json=body).status_code == 201
    assert rows(db, tid)[0] == ("12-03 21:00", "due", "canceled")
    res = client.delete(f"/senior/todos/{tid}/completions/2026-12-03", params={"user_id": "u_123"})
    assert res.status_code == 200
    assert rows(db, tid) == [("12-03 21:00", "due", "canceled"), ("12-03 21:00", "due", "scheduled"),
                             ("12-04 21:00", "due", "scheduled")]


def test_이미_울린_날에_시각을_고치면_그날은_다시_안_울림(client, db, notifier, clock):
    tid = add(client, time="11:00")
    notifier.run_once(at(2026, 12, 3, 11, 0))
    clock.set(2026, 12, 3, 11, 5)
    assert client.patch(f"/senior/todos/{tid}", json={"user_id": "u_123", "time": "12:00"}).status_code == 200
    assert rows(db, tid) == [("12-03 11:00", "due", "sent"), ("12-03 11:10", "repeat", "canceled"),
                             ("12-04 11:00", "due", "canceled"), ("12-04 12:00", "due", "scheduled")]


# ─── 보내기 ─────────────────────────────────────


def test_정한_시각에_보내고_10분_뒤_다시_알림(client, db, notifier, sender):
    tid = add(client)
    assert notifier.run_once(at(2026, 12, 3, 20, 59))["sent"] == 0
    assert notifier.run_once(at(2026, 12, 3, 21, 0, 20))["sent"] == 1
    push = sender.pushes[0]
    assert (push.user_id, push.title, push.body) == (123, "약 드실 시간이에요", "오후 9시 혈압약")
    assert push.data == {"type": "todo_reminder", "reminder_id": reminder_id(db, tid), "reminder_kind": "due",
                         "todo_id": tid, "todo_kind": "medication", "occurrence_date": "2026-12-03"}
    assert rows(db, tid)[:2] == [("12-03 21:00", "due", "sent"), ("12-03 21:10", "repeat", "scheduled")]
    delivery = db.execute("SELECT recipient_id, channel, subject_type, status, provider_message_id, kind, priority"
                          " FROM notification_deliveries").fetchone()
    assert tuple(delivery) == (123, "push", "reminder", "sent", "x1", None, "normal")

    assert notifier.run_once(at(2026, 12, 3, 21, 10, 30))["sent"] == 1  # 다시 알림
    assert sender.pushes[1].body == "혈압약, 다시 알려 드려요"
    assert rows(db, tid)[:2] == [("12-03 21:00", "due", "sent"), ("12-03 21:10", "repeat", "sent")]
    assert notifier.run_once(at(2026, 12, 3, 21, 30))["sent"] == 0  # 그 뒤로는 안 울림


def test_방해_금지_시간에는_다시_알림만_버림(client, db, notifier, sender):
    tid = add(client, time="23:00")  # 어르신이 정한 밤 11시 약은 방해 금지(22~7시)여도 울림
    notifier.run_once(at(2026, 12, 3, 23, 0))
    notifier.run_once(at(2026, 12, 3, 23, 10))
    assert [p.body for p in sender.pushes] == ["오후 11시 혈압약"]
    assert rows(db, tid)[:2] == [("12-03 23:00", "due", "sent"), ("12-03 23:10", "repeat", "canceled")]


def test_방해_금지_시간을_끈_사람은_다시_알림도_보냄(client, db, notifier, sender):
    db.execute("UPDATE user_preferences SET quiet_start = NULL, quiet_end = NULL WHERE user_id = 123")
    add(client, time="23:00")
    notifier.run_once(at(2026, 12, 3, 23, 0))
    notifier.run_once(at(2026, 12, 3, 23, 10))
    assert len(sender.pushes) == 2


def test_끝낸_회차_지운_할_일_너무_늦은_줄은_버림(client, db, notifier, sender):
    done_id = add(client, title="끝낸 약")
    db.execute("INSERT INTO todo_completions (todo_id, occurrence_date, source) VALUES (%s, '2026-12-03', 'tap')",
               (num(done_id),))  # API를 거치지 않아 줄이 안 취소된 경우
    gone = add(client, title="지운 약")
    db.execute("UPDATE todos SET deleted_at = now() WHERE id = %s", (num(gone),))
    late = add(client, title="늦은 약", time="20:00")
    counts = notifier.run_once(at(2026, 12, 3, 21, 0))
    assert sender.pushes == []
    assert counts["dropped"] == 3
    assert [r[2] for r in rows(db, late)][:1] == ["canceled"]  # 20:00 줄을 21:00에 = 30분 넘게 늦음


def test_푸시_토큰이_없으면_실패로_적고_다시_알림을_안_만듦(client, db, db_url):
    tid = add(client)
    n = Notifier(db_url, FakeSender(needs_tokens=True))
    assert n.run_once(at(2026, 12, 3, 21, 0))["failed"] == 1
    assert rows(db, tid)[0] == ("12-03 21:00", "due", "failed")
    assert len(rows(db, tid)) == 2  # 다시 알림 없음 (내일 줄만)
    assert tuple(db.execute("SELECT status, error_code FROM notification_deliveries").fetchone()) == (
        "failed", "NO_PUSH_TOKEN")


def test_토큰은_지운_것을_빼고_넘김(client, db, db_url):
    db.execute("INSERT INTO push_tokens (user_id, platform, token) VALUES (123, 'android', 'tok-a'),"
               " (123, 'ios', 'tok-b'), (789, 'ios', 'guardian')")
    db.execute("UPDATE push_tokens SET revoked_at = now() WHERE token = 'tok-b'")
    add(client)
    s = FakeSender(needs_tokens=True)
    Notifier(db_url, s).run_once(at(2026, 12, 3, 21, 0))
    assert s.pushes[0].tokens == ("tok-a",)


def test_보내는_쪽_오류는_그_줄만_실패하고_다시_보내지_않음(client, db, db_url):
    tid = add(client)
    n = Notifier(db_url, FakeSender(boom=True))
    assert n.run_once(at(2026, 12, 3, 21, 0))["failed"] == 1
    assert rows(db, tid)[0][2] == "failed"
    assert tuple(db.execute("SELECT status, error_code, sent_at FROM notification_deliveries").fetchone()) == (
        "failed", "SEND_ERROR", None)
    assert len(rows(db, tid)) == 2  # 다시 알림 없음 (내일 줄만)
    assert n.run_once(at(2026, 12, 3, 21, 0, 30))["failed"] == 0  # 30초 뒤에 또 보내지 않음


# ─── 리뷰 반영 (#90): 최대 한 번, 한 줄·한 할 일의 오류가 전체를 멈추지 않음 ───


class PeekSender(FakeSender):
    """보내는 순간 다른 연결로 그 줄의 상태를 봄 (보내기 전에 커밋했는지)."""

    def __init__(self, db_url):
        super().__init__()
        self.db_url = db_url
        self.seen: list[tuple] = []

    def send(self, push):
        with psycopg.connect(self.db_url) as other:
            self.seen.append(tuple(other.execute(
                "SELECT r.status, d.status FROM reminders r JOIN notification_deliveries d ON d.subject_id = r.id"
                " WHERE r.id = %s", (num(push.data["reminder_id"]),)).fetchone()))
        return super().send(push)


def test_보내기_전에_sent로_커밋함(client, db, db_url):
    add(client)
    s = PeekSender(db_url)
    Notifier(db_url, s).run_once(at(2026, 12, 3, 21, 0))
    assert s.seen == [("sent", "queued")]
    assert db.execute("SELECT status FROM notification_deliveries").fetchone()[0] == "sent"


def test_보낸_뒤_DB_오류가_나도_같은_줄을_다시_보내지_않음(client, db, notifier, sender, monkeypatch):
    tid = add(client)

    def broken(*_):
        raise psycopg.OperationalError("db gone")

    monkeypatch.setattr(reminders_module, "add_repeat", broken)  # 보낸 뒤 기록하다 DB 오류
    assert notifier.run_once(at(2026, 12, 3, 21, 0))["sent"] == 1
    for minute, sec in ((0, 30), (1, 0), (1, 30)):  # 30초마다 다시 돌아도
        notifier.run_once(at(2026, 12, 3, 21, minute, sec))
    assert len(sender.pushes) == 1  # 복약 푸시는 한 번만
    assert rows(db, tid)[0] == ("12-03 21:00", "due", "sent")
    # 기록이 롤백돼서 발송 기록은 queued로 남음 (보냈는지 모름 = 다시 보내지 않음)
    assert [r[0] for r in db.execute("SELECT status FROM notification_deliveries")] == ["queued"]


def test_한_줄_준비가_실패해도_다른_사람_알림은_보냄(client, db, notifier, sender, monkeypatch):
    db.execute("INSERT INTO users (id, role, name, timezone) OVERRIDING SYSTEM VALUE VALUES "
               "(124, 'senior', '이순자', 'Asia/Seoul')")
    bad = add(client, title="깨진 약")
    good = add(client, user_id="u_124", title="관절약")
    real = notifier_module.reminder_message

    def flaky(kind, title, *args):
        if title == "깨진 약":
            raise KeyError("boom")
        return real(kind, title, *args)

    monkeypatch.setattr(notifier_module, "reminder_message", flaky)
    counts = notifier.run_once(at(2026, 12, 3, 21, 0))
    assert (counts["sent"], counts["failed"]) == (1, 1)
    assert [p.user_id for p in sender.pushes] == [124]
    assert rows(db, bad)[0][2] == "failed" and rows(db, good)[0][2] == "sent"
    assert notifier.run_once(at(2026, 12, 3, 21, 0, 30))["failed"] == 0  # 실패한 줄을 30초마다 되풀이하지 않음


def test_할_일_하나_채우기가_실패해도_다른_사용자_알림은_보냄(client, db, notifier, sender, monkeypatch):
    db.execute("INSERT INTO users (id, role, name, timezone) OVERRIDING SYSTEM VALUE VALUES "
               "(124, 'senior', '이순자', 'Asia/Seoul')")
    bad = add(client, title="깨진 약")
    good = add(client, user_id="u_124", title="관절약")
    later = add(client, user_id="u_124", title="저녁약", time="22:00")
    db.execute("DELETE FROM reminders")  # 줄은 스레드가 채우게
    real = reminders_module.plan

    def flaky(conn, todo, user, now):
        if todo["id"] == num(bad):
            conn.execute("SELECT 1/0")  # DB 오류 (savepoint로 되돌려야 뒤 할 일이 됨)
        return real(conn, todo, user, now)

    monkeypatch.setattr(reminders_module, "plan", flaky)
    counts = notifier.run_once(at(2026, 12, 3, 21, 0))
    assert counts["planned"] == 4  # 깨진 할 일만 빼고 오늘·내일 두 개씩
    assert counts["sent"] == 1 and [p.user_id for p in sender.pushes] == [124]
    assert rows(db, bad) == [] and len(rows(db, good)) == 3 and len(rows(db, later)) == 2
    assert notifier._last_top_up == at(2026, 12, 3, 21, 0)  # 30초마다 다시 채우지 않음


def test_채우기가_통째로_실패해도_이미_있는_줄은_보냄(client, db, notifier, sender, monkeypatch):
    add(client)

    def broken(conn, now):
        conn.execute("SELECT 1/0")

    monkeypatch.setattr(notifier_module, "top_up", broken)
    counts = notifier.run_once(at(2026, 12, 3, 21, 0))
    assert counts["sent"] == 1 and counts["planned"] == 0


# ─── T6 버튼 ────────────────────────────────────


def test_10분_뒤에_다시_알려_줘요(client, db, notifier, sender, clock):
    tid = add(client)
    notifier.run_once(at(2026, 12, 3, 21, 0))
    due = reminder_id(db, tid)
    clock.set(2026, 12, 3, 21, 4)
    res = client.post(f"/senior/reminders/{due}/snooze", json={"user_id": "u_123"})
    assert res.status_code == 200, res.text
    assert res.json() == {"reminder_id": due, "repeat_reminder_id": reminder_id(db, tid, "repeat"),
                          "repeat_at": "2026-12-03T21:14:00+09:00"}
    assert notifier.run_once(at(2026, 12, 3, 21, 10))["sent"] == 0  # 21:10에는 안 울리고
    assert notifier.run_once(at(2026, 12, 3, 21, 14))["sent"] == 1  # 누른 때부터 10분 뒤
    clock.set(2026, 12, 3, 21, 15)
    again = client.post(f"/senior/reminders/{due}/snooze", json={"user_id": "u_123"})
    assert error(again) == (409, "REPEAT_NOT_AVAILABLE")  # 다시 알림은 한 번


def test_방해_금지_시간에_걸리는_미루기는_거절하고_원래_다시_알림은_둠(client, db, notifier, sender, clock):
    tid = add(client, time="21:45")
    notifier.run_once(at(2026, 12, 3, 21, 45))
    due = reminder_id(db, tid)
    clock.set(2026, 12, 3, 21, 52)  # 10분 뒤 22:02는 방해 금지 (22~7시)
    res = client.post(f"/senior/reminders/{due}/snooze", json={"user_id": "u_123"})
    assert error(res) == (409, "QUIET_HOURS")
    assert res.json()["error"]["message"] == "지금은 방해 금지 시간이라 다시 알려 드릴 수 없어요"
    assert rows(db, tid)[1] == ("12-03 21:55", "repeat", "scheduled")  # 원래 다시 알림은 그대로
    assert notifier.run_once(at(2026, 12, 3, 21, 55))["sent"] == 1


def test_방해_금지_시간을_끈_사람은_밤에도_미룰_수_있음(client, db, notifier, clock):
    db.execute("UPDATE user_preferences SET quiet_start = NULL, quiet_end = NULL WHERE user_id = 123")
    tid = add(client, time="21:45")
    notifier.run_once(at(2026, 12, 3, 21, 45))
    clock.set(2026, 12, 3, 21, 52)
    res = client.post(f"/senior/reminders/{reminder_id(db, tid)}/snooze", json={"user_id": "u_123"})
    assert res.status_code == 200 and res.json()["repeat_at"] == "2026-12-03T22:02:00+09:00"


def test_울리기_전에는_미루기가_없음(client, db):
    tid = add(client)
    res = client.post(f"/senior/reminders/{reminder_id(db, tid)}/snooze", json={"user_id": "u_123"})
    assert error(res) == (409, "REPEAT_NOT_AVAILABLE")


def test_알겠어요는_다시_알림만_취소하고_끝냄으로_적지_않음(client, db, notifier, sender):
    tid = add(client, kind="appointment", title="치과 예약", date="2026-12-03", time="15:30", repeat=None)
    notifier.run_once(at(2026, 12, 3, 15, 30))
    due = reminder_id(db, tid)
    for _ in range(2):  # 여러 번 눌러도 같음
        res = client.post(f"/senior/reminders/{due}/ack", json={"user_id": "u_123"})
        assert res.json() == {"reminder_id": due, "acknowledged": True}
    assert rows(db, tid) == [("12-03 15:30", "due", "sent"), ("12-03 15:40", "repeat", "canceled")]
    assert db.execute("SELECT count(*) FROM todo_completions").fetchone()[0] == 0
    assert notifier.run_once(at(2026, 12, 3, 15, 40))["sent"] == 0


def test_알림_버튼으로_먹었어요하면_다시_알림_취소(client, db, notifier):
    tid = add(client)
    notifier.run_once(at(2026, 12, 3, 21, 0))
    client.post(f"/senior/todos/{tid}/completions", json={
        "request_id": str(uuid.uuid4()), "user_id": "u_123", "occurrence_date": "2026-12-03",
        "source": "reminder_button"})
    assert rows(db, tid)[1] == ("12-03 21:10", "repeat", "canceled")


def test_알림_버튼_없는_알림(client, db):
    db.execute("INSERT INTO users (id, role, name, timezone) OVERRIDING SYSTEM VALUE VALUES "
               "(124, 'senior', '이순자', 'Asia/Seoul')")
    tid = add(client)
    due = reminder_id(db, tid)
    assert error(client.post(f"/senior/reminders/{due}/ack", json={"user_id": "u_124"})) == (404, "REMINDER_NOT_FOUND")
    assert error(client.post("/senior/reminders/r_999/snooze", json={"user_id": "u_123"})) == (
        404, "REMINDER_NOT_FOUND")
    assert error(client.post("/senior/reminders/t_1/ack", json={"user_id": "u_123"})) == (404, "REMINDER_NOT_FOUND")
    db.execute("UPDATE todos SET deleted_at = now()")
    assert error(client.post(f"/senior/reminders/{due}/ack", json={"user_id": "u_123"})) == (404, "REMINDER_NOT_FOUND")


@pytest.mark.parametrize("path", ["snooze", "ack"])
def test_로그인_전에는_배포에서_알림_버튼을_막음(db, db_url, clock, path):
    with make_client(db_url, clock, dev=False) as prod:
        res = prod.post(f"/senior/reminders/r_1/{path}", json={"user_id": "u_123"})
    assert error(res) == (401, "UNAUTHORIZED")


def test_서버를_켜면_알림_스레드가_돌고_끄면_멈춤(db, db_url, clock):
    import threading

    with make_client(db_url, clock, notifier="log"):
        assert any(t.name == "notifier" for t in threading.enumerate())
    assert not any(t.name == "notifier" and t.is_alive() for t in threading.enumerate())


def test_방해_금지_직전에_받아_준_다시_알림은_스레드가_늦게_돌아도_보냄(client, db, notifier, sender, clock):
    # 21:49:50에 미루기 → 21:59:50. 스레드가 22:00:10에 돌아도 정한 시각 기준이라 버리지 않음 (#90 A 재리뷰)
    tid = add(client, time="21:45")
    notifier.run_once(at(2026, 12, 3, 21, 45))
    clock.set(2026, 12, 3, 21, 49, 50)
    res = client.post(f"/senior/reminders/{reminder_id(db, tid)}/snooze", json={"user_id": "u_123"})
    assert res.status_code == 200 and res.json()["repeat_at"] == "2026-12-03T21:59:50+09:00"
    assert notifier.run_once(at(2026, 12, 3, 22, 0, 10))["sent"] == 1
    assert sender.pushes[-1].body == "혈압약, 다시 알려 드려요"


def test_미루는_시각에_같은_할_일의_다른_알림이_있으면_1분_밀음(client, db, notifier, clock):
    tid = add(client)
    notifier.run_once(at(2026, 12, 3, 21, 0))
    db.execute("INSERT INTO reminders (todo_id, occurrence_date, scheduled_at, kind) VALUES (%s, '2026-12-04', %s, 'due')",
               (num(tid), at(2026, 12, 3, 21, 14)))
    clock.set(2026, 12, 3, 21, 4)
    res = client.post(f"/senior/reminders/{reminder_id(db, tid)}/snooze", json={"user_id": "u_123"})
    assert res.status_code == 200, res.text  # 500(UniqueViolation)이 아니라
    assert res.json()["repeat_at"] == "2026-12-03T21:15:00+09:00"


def test_알겠어요는_일정_알림에만(client, db, notifier):
    tid = add(client)  # 혈압약
    notifier.run_once(at(2026, 12, 3, 21, 0))
    res = client.post(f"/senior/reminders/{reminder_id(db, tid)}/ack", json={"user_id": "u_123"})
    assert error(res) == (400, "INVALID_REQUEST")
    assert rows(db, tid)[1] == ("12-03 21:10", "repeat", "scheduled")  # 약 다시 알림은 그대로


def test_상세와_고치기_응답의_reminder(client, db, monkeypatch):
    # 앱이 "소리로 알려 드려요"를 이걸로 정함 (#96 A 리뷰). 발송기가 없으면 false
    res = client.post("/senior/todos", json={"request_id": str(uuid.uuid4()), "user_id": "u_123", "kind": "task",
                                             "title": "손으로", "date": "2026-12-04", "time": "09:00",
                                             "time_hint": None, "repeat": None})
    tid = res.json()["todo_id"]
    get = lambda: client.get(f"/senior/todos/{tid}", params={"user_id": "u_123"}).json()
    assert get()["reminder"] is False
    monkeypatch.setattr(config_module, "DELIVERING", frozenset({"off"}))  # 폰에 보내는 발송기가 있다고 침
    assert get()["reminder"] is True
    patched = client.patch(f"/senior/todos/{tid}", json={"user_id": "u_123", "time": None, "time_hint": None})
    assert (patched.json()["next_at"], patched.json()["reminder"]) == (None, False)  # 시각 미정이면 알림 없음
