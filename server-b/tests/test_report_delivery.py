from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from unittest.mock import MagicMock

import pytest
from test_guardian_reports import detail, listing, opened, report
from test_reports import body, consent, error, send

from conftest import KST
from connect.expo_push import ExpoSender
from connect.notifier import LogSender, Notifier, SendResult
from connect.report_delivery import run_due


class Sender:
    needs_tokens = False

    def __init__(self, result=None):
        self.pushes = []
        self.result = result or SendResult(True, provider_message_id="push-42")

    def send(self, push):
        self.pushes.append(push)
        return self.result


def tick(db_url, sender, day, hour, minute=0):
    return Notifier(db_url, sender).run_once(datetime(2026, 12, day, hour, minute, tzinfo=KST))


def set_time(client, value, user="u_789"):
    return client.put("/guardian/preferences", json={"user_id": user, "report_receive_time": value})


def paid(db, plan="basic"):
    db.execute("INSERT INTO subscriptions (user_id, payer_id, plan, status) VALUES (123, 789, %s, 'active')", (plan,))


def second_guardian(db):
    guardian = db.execute("INSERT INTO users (role, name) VALUES ('guardian', '보호자2') RETURNING id").fetchone()[0]
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, %s)", (guardian,))
    return f"u_{guardian}"


def test_보호자별_일간_예약과_수신시각_변경(db, db_url, client):
    paid(db, "premium")
    other = second_guardian(db)
    assert set_time(client, "21:30").json() == {"report_receive_time": "21:30"}
    assert set_time(client, "19:00", other).status_code == 200
    result = send(client, date="2026-12-03").json()
    assert [d["scheduled_at"] for d in result["deliveries"]] == [
        "2026-12-03T21:30:00+09:00", "2026-12-04T19:00:00+09:00",
    ]
    assert set_time(client, "21:45").status_code == 200
    saved = client.get("/guardian/preferences", params={"user_id": "u_789"})
    assert saved.json() == {"report_receive_time": "21:45"}
    sender = Sender()
    assert "report_sent" not in tick(db_url, sender, 3, 20, 59)
    assert "report_sent" not in tick(db_url, sender, 3, 21)
    assert listing(client) == []
    assert set_time(client, None).json() == {"report_receive_time": None}
    assert tick(db_url, sender, 3, 21, 1)["report_sent"] == 1
    assert sender.pushes[-1].body == body()["brief"]
    assert sender.pushes[-1].data["report_id"] == result["report_id"]
    assert detail(client, result["report_id"]).status_code == 200
    assert detail(client, result["report_id"], other).status_code == 404
    assert tick(db_url, sender, 4, 19)["report_sent"] == 1
    assert str(sender.pushes[-1].user_id) == other[2:]


def test_무료_묶음을_다음_날에_받도록_정하면_발송_전의_늦은_요약도_합침(db_url, client, clock):
    set_time(client, "08:00")
    first = send(client, date="2026-12-04").json()
    assert first["deliveries"][0]["scheduled_at"] == "2026-12-07T08:00:00+09:00"
    clock.set(2026, 12, 7, 7, 30)
    late = send(client, date="2026-12-06").json()
    assert late["deliveries"][0]["scheduled_at"] == "2026-12-07T08:00:00+09:00"
    sender = Sender()
    assert tick(db_url, sender, 7, 8)["report_sent"] == 2
    [push] = sender.pushes
    assert push.data["week_ending"] == "2026-12-06"


def test_무료_일요일에_한번만_묶어서_보내고_요금제_안내(db, db_url, client, clock):
    first = send(client, date="2026-12-03").json()["report_id"]
    second = send(client, date="2026-12-04").json()["report_id"]
    sender = Sender()
    assert "report_sent" not in tick(db_url, sender, 6, 20, 59)
    assert listing(client) == []
    assert tick(db_url, sender, 6, 21)["report_sent"] == 2
    [push] = sender.pushes
    assert push.data["week_ending"] == "2026-12-06"
    assert "요약 2개" in push.body and "기본 요금제" in push.body
    assert {r["report_id"] for r in listing(client)} == {first, second}
    assert "report_sent" not in tick(db_url, sender, 6, 21, 1)
    clock.set(2026, 12, 6, 21, 1)
    late = send(client, date="2026-12-06").json()
    assert late["deliveries"][0]["scheduled_at"] == "2026-12-13T21:00:00+09:00"


def test_방해금지로_미룬_주간_묶음에_지난주_요약_포함(db_url, client, clock):
    set_time(client, "22:15")
    send(client, date="2026-12-04")
    sender = Sender()
    assert tick(db_url, sender, 6, 22, 15)["report_deferred"] == 1
    clock.set(2026, 12, 7, 6, 30)
    late = send(client, date="2026-12-06").json()
    assert late["deliveries"][0]["scheduled_at"] == "2026-12-07T07:00:00+09:00"
    assert tick(db_url, sender, 7, 7)["report_sent"] == 2
    assert len(sender.pushes) == 1


def test_유료_플랜의_지난_미예약_요약은_푸시_없이_공개(db, db_url, client):
    paid(db)
    consent(db, "schedule")
    rid = send(client, date="2026-12-03").json()["report_id"]
    db.execute("UPDATE notification_deliveries SET status = 'queued', scheduled_at = NULL")
    sender = Sender()
    assert tick(db_url, sender, 4, 21)["report_dropped"] == 1
    assert sender.pushes == []
    assert set(detail(client, rid).json()["sections"]) == {"schedule"}
    assert error(send(client, date="2026-12-03")) == (409, "ALREADY_SENT")


def test_보호자별_발송_동의_스냅샷과_철회(db, db_url, client):
    paid(db)
    other = second_guardian(db)
    set_time(client, "21:50", other)
    consent(db, "schedule")
    rid = send(client, date="2026-12-03").json()["report_id"]
    sender = Sender()
    assert tick(db_url, sender, 3, 21)["report_sent"] == 1
    consent(db, "health")
    assert tick(db_url, sender, 3, 21, 50)["report_sent"] == 1
    assert set(detail(client, rid).json()["sections"]) == {"schedule"}
    assert set(detail(client, rid, other).json()["sections"]) == {"schedule", "health"}
    consent(db, "schedule", "revoke")
    assert detail(client, rid).json()["sections"] == {}
    assert set(detail(client, rid, other).json()["sections"]) == {"health"}
    assert error(send(client, date="2026-12-03")) == (409, "ALREADY_SENT")
    legacy = report(db, "2026-12-01", scope=None)
    assert detail(client, legacy).json()["sections"] == {}


def test_방해금지_시각은_연기하고_끊긴_보호자는_제외(db, db_url, client):
    paid(db)
    rid = send(client, date="2026-12-03").json()["report_id"]
    set_time(client, "22:15")
    sender = Sender()
    assert tick(db_url, sender, 3, 22, 15)["report_deferred"] == 1
    assert detail(client, rid).status_code == 404
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert tick(db_url, sender, 4, 7)["report_dropped"] == 1
    assert sender.pushes == []


def test_로그모드는_예약을_보존함(db, db_url, client):
    paid(db)
    rid = send(client, date="2026-12-03").json()["report_id"]
    assert "report_sent" not in tick(db_url, LogSender(), 3, 21)
    assert db.execute("SELECT status FROM notification_deliveries").fetchone() == ("scheduled",)
    assert detail(client, rid).status_code == 404


def test_일간_요약_Expo에_brief로_보내고_ticket을_남김(db, db_url, client, monkeypatch):
    paid(db)
    consent(db, "health")
    token = "ExpoPushToken[guardian_report]"
    assert client.put("/guardian/push-token", json={
        "user_id": "u_789", "platform": "ios", "token": token,
    }).status_code == 200
    rid = send(client, date="2026-12-03").json()["report_id"]
    sender = ExpoSender()

    def post(path, payload):
        assert path == "send"
        [message] = payload
        assert (message["to"], message["body"], message["channelId"]) == (token, body()["brief"], "normal")
        assert message["data"] == {"type": "guardian_report", "senior_id": "u_123", "report_id": rid}
        assert set(detail(client, rid).json()["sections"]) == {"health"}
        return [{"status": "ok", "id": "daily-ticket"}]

    monkeypatch.setattr(sender, "_post", post)
    assert tick(db_url, sender, 3, 21)["report_sent"] == 1
    assert db.execute("SELECT ticket_id FROM expo_push_receipts").fetchone() == ("daily-ticket",)
    assert detail(client, rid).status_code == 200


def test_대상_조회가_실패하면_현재_배치를_중단함():
    conn = MagicMock(broken=False)
    conn.execute.side_effect = RuntimeError("could not select a target")
    run_due(conn, Sender(), datetime(2026, 12, 3, 21, tzinfo=KST), batch=3)
    conn.execute.assert_called_once()


@pytest.mark.parametrize("push_error", ["NO_PUSH_TOKEN", "PUSH_REJECTED", "SEND_UNCONFIRMED"])
def test_푸시가_실패해도_공유한_요약을_앱에서_열수_있음(db, db_url, client, push_error):
    class FailingSender(Sender):
        needs_tokens = push_error == "NO_PUSH_TOKEN"

        def send(self, push):
            if push_error == "SEND_UNCONFIRMED":
                raise RuntimeError("provider response unavailable")
            return super().send(push)

    paid(db)
    consent(db, "schedule")
    payload = body(date="2026-12-03")
    rid = send(client, **payload).json()["report_id"]
    assert detail(client, rid).status_code == 404
    sender = FailingSender(SendResult(False, push_error))
    assert tick(db_url, sender, 3, 21)["report_failed"] == 1
    assert db.execute(
        "SELECT status, error_code, report_shared_sections, sent_at FROM notification_deliveries",
    ).fetchone() == ("failed", push_error, ["schedule"], None)
    assert [r["report_id"] for r in listing(client)] == [rid]
    assert set(detail(client, rid).json()["sections"]) == {"schedule"}
    consent(db, "health")
    assert set(detail(client, rid).json()["sections"]) == {"schedule"}
    consent(db, "schedule", "revoke")
    assert detail(client, rid).json()["sections"] == {}
    assert opened(client, rid).json()["opened_at"] is not None
    assert send(client, **payload).status_code == 202
    assert error(send(client, date="2026-12-03")) == (409, "ALREADY_SENT")
    assert "report_failed" not in tick(db_url, sender, 3, 21, 1)


def test_기존_발송실패에_공유_스냅샷이_없으면_기본_요약만_공개(db, client):
    consent(db, "health")
    rid = report(db, status="failed")
    assert [r["report_id"] for r in listing(client)] == [rid]
    assert detail(client, rid).json()["sections"] == {}


def test_기존_대기_요약도_예약한_뒤_발송함(db, db_url, client):
    rid = report(db, day="2026-12-03", status="queued")
    sender = Sender()
    assert tick(db_url, sender, 4, 20)["report_deferred"] == 1
    assert sender.pushes == []
    assert tick(db_url, sender, 6, 21)["report_sent"] == 1
    assert detail(client, rid).status_code == 200


def test_발송이_진행되는_동안_다른_워커가_같은_주간_푸시를_보내지_않음(db, db_url, client):
    payload = body(date="2026-12-03")
    send(client, **payload)
    entered, release = Event(), Event()

    class BlockingSender(Sender):
        def send(self, push):
            entered.set()
            assert release.wait(5)
            return super().send(push)

    sender = BlockingSender()
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(tick, db_url, sender, 6, 21)
        try:
            assert entered.wait(5)
            retry = send(client, **payload)
            assert retry.status_code == 202
            assert retry.json()["deliveries"][0]["push_result"] == "unconfirmed"
            assert error(send(client, date="2026-12-03")) == (409, "ALREADY_SENT")
            assert "report_sent" not in tick(db_url, sender, 6, 21)
            assert len(listing(client)) == 1
        finally:
            release.set()
        assert pending.result(5)["report_sent"] == 1
    assert len(sender.pushes) == 1
    assert "push_result" not in send(client, **payload).json()["deliveries"][0]


def test_요약_시각_설정은_보호자만_가능하고_입력_형식을_검사(db, client):
    assert error(set_time(client, "21:00", "u_123")) == (403, "NOT_GUARDIAN")
    assert error(set_time(client, "24:00")) == (400, "INVALID_REQUEST")
    assert error(set_time(client, True)) == (400, "INVALID_REQUEST")
    assert error(client.put("/guardian/preferences", json={"user_id": "u_789"})) == (400, "INVALID_REQUEST")


def test_앞_단계가_트랜잭션을_열어도_공개를_커밋한_뒤_푸시함(db, db_url, client, monkeypatch):
    # #123 리뷰: 긴급 알림 단계가 블록 밖에서 읽어 암묵적 트랜잭션을 열면 요약 공개가 커밋되지 않은 채 푸시가 나갔음
    import psycopg

    from connect import alerts

    def opens_transaction(conn, sender, now):
        conn.execute("SELECT 1")
        return {}

    monkeypatch.setattr(alerts, "run_due", opens_transaction)
    paid(db)
    send(client, date="2026-12-03")
    seen = []

    class Watching(Sender):
        def send(self, push):
            with psycopg.connect(db_url) as other:
                seen.append(other.execute("SELECT status FROM notification_deliveries").fetchone()[0])
            return super().send(push)

    assert tick(db_url, Watching(), 3, 21)["report_sent"] == 1
    assert seen == ["failed"]  # 다른 연결에서도 푸시 전에 공개(failed+UNCONFIRMED)가 보임


def test_한_보호자의_줄이_고장나도_다른_보호자에게_보냄(db, db_url, client, monkeypatch):
    # #123 리뷰: 가장 이른 줄의 준비가 매번 실패하면 같은 어르신의 다른 보호자 줄에 닿지 못했음
    from connect import report_delivery

    paid(db)
    other = second_guardian(db)
    set_time(client, "21:30", other)
    for day in (1, 2, 3):
        send(client, date=f"2026-12-{day:02}", request_id=f"00000000-0000-4000-8000-0000000000a{day}")
    real = report_delivery.load_user

    def broken(conn, ref):
        if ref == "u_789":
            raise RuntimeError("broken guardian")
        return real(conn, ref)

    monkeypatch.setattr(report_delivery, "load_user", broken)
    sender = Sender()
    assert tick(db_url, sender, 3, 21, 30)["report_sent"] == 3
    assert [str(p.user_id) for p in sender.pushes] == [other[2:]] * 3
    tick(db_url, sender, 3, 21, 31)
    assert tick(db_url, sender, 3, 21, 32)["report_failed"] == 3
    assert db.execute(
        "SELECT DISTINCT status, error_code, report_shared_sections FROM notification_deliveries WHERE recipient_id = 789"
    ).fetchall() == [("failed", "REPORT_PREPARATION_FAILED", None)]
    assert "report_failed" not in tick(db_url, sender, 3, 21, 33)


def test_끊겨서_취소된_보호자가_다시_연결되면_새_버전을_받음(db, db_url, client):
    # #123 리뷰: UNLINKED로 취소된 줄이 있으면 다시 연결된 보호자에게 새 줄을 만들지 않았음
    paid(db)
    send(client, date="2026-12-03")
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    sender = Sender()
    assert tick(db_url, sender, 3, 21)["report_dropped"] == 1
    db.execute("UPDATE guardian_links SET status = 'active', revoked_at = NULL")
    again = send(client, date="2026-12-03", request_id="00000000-0000-4000-8000-0000000000a2").json()
    assert [d["status"] for d in again["deliveries"]] == ["canceled", "scheduled"]
    assert tick(db_url, sender, 3, 21, 1)["report_sent"] == 1


def test_무료_일요일_요약이_자정_넘어_와도_그날_아침_묶음으로(client, clock):
    # #123 재리뷰: 그 주에 다른 요약이 없으면 다음 일요일 묶음(8일 뒤)으로 밀렸음
    set_time(client, "07:00")
    clock.set(2026, 12, 7, 0, 30)
    late = send(client, date="2026-12-06").json()
    assert late["deliveries"][0]["scheduled_at"] == "2026-12-07T07:00:00+09:00"


def test_무료_지난주_발송_시각을_지났어도_미발송_묶음은_바로_보냄(db_url, client, clock):
    clock.set(2026, 12, 7, 9, 0)
    late = send(client, date="2026-12-06").json()
    assert late["deliveries"][0]["scheduled_at"] == "2026-12-06T21:00:00+09:00"
    sender = Sender()
    assert tick(db_url, sender, 7, 9)["report_sent"] == 1
    assert sender.pushes[0].data["week_ending"] == "2026-12-06"


def test_어르신_쪽_오류는_한_차례에_몇_번만_시도함(db, db_url, client, monkeypatch):
    # #123 재리뷰: 어르신 쪽 오류면 예약 줄마다 한 번씩 실패해 차례의 BATCH를 다 썼음
    from connect import report_delivery

    paid(db)
    for _ in range(5):
        second_guardian(db)
    send(client, date="2026-12-03")
    calls = []

    def broken(conn, sid):
        calls.append(sid)
        raise RuntimeError("broken senior")

    monkeypatch.setattr(report_delivery, "_senior_name", broken)
    assert "report_sent" not in tick(db_url, Sender(), 3, 21)
    assert len(calls) == report_delivery.SENIOR_FAILURES


def test_요약_단계가_실패해도_앞_단계_집계를_돌려줌(db_url, monkeypatch):
    # #123 재리뷰: 요약 단계 예외가 run_once 밖으로 나가 '알림: {counts}' 로그가 남지 않았음
    from connect import report_delivery

    def broken(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(report_delivery, "run_due", broken)
    assert isinstance(tick(db_url, Sender(), 3, 21), dict)
