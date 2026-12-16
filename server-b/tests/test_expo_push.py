import json
import time
from datetime import UTC, datetime, timedelta
from io import BytesIO
from urllib.error import HTTPError, URLError

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from test_alerts import created

from conftest import SERVER_KEY
from connect import expo_push
from connect.config import Settings
from connect.main import create_app, get_now
from connect.notifier import Notifier
from connect.push import Push

TOKEN = "ExpoPushToken[guardian_1]"
OTHER = "ExponentPushToken[guardian_2]"
EXPIRED = "ExpoPushToken[expired]"


def register(client, token=TOKEN, user_id="u_789"):
    return client.put("/guardian/push-token", json={"user_id": user_id, "platform": "android", "token": token})


def test_registration_is_idempotent_and_dev_only(client, db, db_url):
    assert register(client).json() == {"registered": True}
    assert register(client).status_code == 200
    assert register(client, token="native-token").status_code == 400
    assert register(client, user_id="u_123").status_code == 403
    with TestClient(create_app(Settings(database_url=db_url, server_key=SERVER_KEY))) as deployed:
        assert register(deployed).status_code == 401
    assert db.execute("SELECT user_id, platform, revoked_at FROM push_tokens").fetchall() == [(789, "android", None)]


def test_registration_moves_token_and_old_receipt_cannot_revoke_it(db, db_url, clock, monkeypatch):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '박민수')")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, 790)")
    sent = []

    def post(_, path, payload, **_kw):
        if path == "send":
            [message] = payload
            assert message["to"] == TOKEN
            ticket = f"ticket-{len(sent)}"
            sent.append(ticket)
            return [{"id": ticket, "status": "ok"}]
        assert path == "getReceipts"
        assert payload == {"ids": sent}
        return {
            "ticket-0": {"status": "error", "details": {"error": "DeviceNotRegistered"}},
            "ticket-1": {"status": "ok"},
        }

    monkeypatch.setattr(expo_push.ExpoSender, "_post", post)
    app = create_app(Settings(database_url=db_url, dev=True, server_key=SERVER_KEY, notifier="expo"))
    app.dependency_overrides[get_now] = lambda: clock.now
    with TestClient(app) as client:
        for guardian_id in ("u_789", "u_790"):
            assert register(client, user_id=guardian_id).json() == {"registered": True}
            deliveries = created(client)["deliveries"]
            assert {d["guardian_id"]: d["status"] for d in deliveries if d["kind"] == "alert"} == {
                "u_789": "sent" if guardian_id == "u_789" else "failed",
                "u_790": "sent" if guardian_id == "u_790" else "failed",
            }

    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        expo_push.ExpoSender().check_receipts(conn, datetime.now(UTC) + timedelta(minutes=16))

    assert db.execute("SELECT user_id, revoked_at FROM push_tokens").fetchall() == [(790, None)]
    assert db.execute("""
        SELECT receipt.ticket_id, delivery.recipient_id, receipt.error_code
        FROM expo_push_receipts receipt JOIN notification_deliveries delivery ON delivery.id = receipt.delivery_id
        ORDER BY receipt.ticket_id
    """).fetchall() == [("ticket-0", 789, "DeviceNotRegistered"), ("ticket-1", 790, None)]


def test_retry_http_rate_limit_and_do_not_repeat_uncertain_request(monkeypatch):
    requests = []

    def post(request, timeout):
        requests.append((request, timeout))
        if len(requests) == 1:
            raise HTTPError(request.full_url, 429, "status", {}, BytesIO())
        if len(requests) == 3:
            raise URLError("timeout")
        return BytesIO(b'{"data":[{"status":"ok","id":"ticket"}]}')

    monkeypatch.setattr(expo_push, "urlopen", post)
    monkeypatch.setattr(expo_push.time, "sleep", lambda _seconds: None)
    sender = expo_push.ExpoSender("bearer-token")
    push = Push(789, (TOKEN,), "사기 의심", "감지 시각 12월 3일 오전 10시", {"type": "guardian_alert"}, urgent=True)

    assert sender.send(push).provider_message_id == "ticket"
    assert len(requests) == 2
    request, timeout = requests[1]
    assert request.full_url.endswith("/send") and timeout == 3
    assert request.get_header("Authorization") == "Bearer bearer-token"
    [message] = json.loads(request.data)
    assert message["ttl"] == 30 * 60
    assert (message["to"], message["channelId"], message["priority"], message["interruptionLevel"]) == (
        TOKEN, "urgent", "high", "time-sensitive",
    )
    assert sender.send(push).error_code == "EXPO_UNCONFIRMED"
    assert len(requests) == 3


@pytest.mark.parametrize("second_succeeds", [False, True])
def test_alert_persists_each_ticket_and_receipts_revoke_only_current_registration(
    db, db_url, clock, monkeypatch, second_succeeds,
):
    class FastAppClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(hours=2)

    monkeypatch.setattr(expo_push, "datetime", FastAppClock)
    receipt_time = datetime.now(UTC) + timedelta(minutes=16)

    def post(_, path, payload, **_kw):
        if path == "send":
            assert [item["to"] for item in payload] == [TOKEN, OTHER, EXPIRED]
            assert all(item["body"] == "감지 시각 12월 3일 오전 10시" for item in payload)
            return [
                {"id": "first", "status": "ok"}, {"id": "second", "status": "ok"},
                {"status": "error", "details": {"error": "DeviceNotRegistered"}},
            ]
        assert path == "getReceipts"
        assert payload == {"ids": ["first", "second"]}
        # 다른 연결에서도 HTTP 호출 전에 선점 변경이 커밋된 것이 보인다.
        assert db.execute("SELECT min(next_check_at) FROM expo_push_receipts").fetchone()[0] == (
            receipt_time + timedelta(minutes=5)
        )
        failure = {"status": "error", "details": {"error": "DeviceNotRegistered"}}
        return {"first": failure, "second": {"status": "ok"} if second_succeeds else failure}

    monkeypatch.setattr(expo_push.ExpoSender, "_post", post)
    app = create_app(Settings(database_url=db_url, dev=True, server_key=SERVER_KEY, notifier="expo"))
    app.dependency_overrides[get_now] = lambda: clock.now
    with TestClient(app) as client:
        for token in (TOKEN, OTHER, EXPIRED):
            assert register(client, token=token).status_code == 200
        assert created(client)["deliveries"][0]["status"] == "sent"
        assert register(client).status_code == 200  # 첫 기기는 발송 뒤 새로 등록함

    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        expo_push.ExpoSender().check_receipts(conn, receipt_time)
    assert db.execute("SELECT ticket_id, error_code FROM expo_push_receipts ORDER BY ticket_id").fetchall() == [
        ("first", "DeviceNotRegistered"), ("second", None if second_succeeds else "DeviceNotRegistered"),
    ]
    assert db.execute("SELECT token, revoked_at IS NOT NULL FROM push_tokens ORDER BY id").fetchall() == [
        (TOKEN, False), (OTHER, not second_succeeds), (EXPIRED, True),
    ]
    assert db.execute("SELECT status, error_code FROM notification_deliveries WHERE kind = 'alert'").fetchone() == (
        ("sent", None) if second_succeeds else ("failed", "EXPO_RECEIPTS_FAILED")
    )


def test_slow_expo_queues_urgent_alerts_and_answers_within_a_safety_timeout(db, db_url, clock, monkeypatch):
    # #127 리뷰: 보호자 수와 상관없이 A의 safety 타임아웃(5초) 안에 응답, 못 보낸 줄은 알림 스레드가 보냄
    for gid in range(790, 796):
        db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (%s, 'guardian', '보호자')",
                   (gid,))
        db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, %s)", (gid,))
    calls = []

    def slow(request, timeout):
        calls.append(timeout)
        if len(calls) == 1:
            raise HTTPError(request.full_url, 503, "status", {}, BytesIO())
        time.sleep(5.1)  # Simulate an HTTP operation that outlives the socket timeout.
        raise URLError("timeout")

    monkeypatch.setattr(expo_push, "urlopen", slow)
    app = create_app(Settings(database_url=db_url, dev=True, server_key=SERVER_KEY, notifier="expo"))
    app.dependency_overrides[get_now] = lambda: clock.now
    with TestClient(app) as client:
        for gid in ["u_789", *(f"u_{g}" for g in range(790, 796))]:
            assert register(client, token=f"ExpoPushToken[{gid}]", user_id=gid).status_code == 200
        started = time.monotonic()
        r = created(client)
        assert time.monotonic() - started < 5
    assert all(t <= expo_push.QUICK_TIMEOUT for t in calls)
    assert len(calls) < 7  # 마감을 넘긴 보호자는 부르지도 않음, 재시도도 없음
    queued = [d for d in r["deliveries"] if d["status"] == "queued"]
    assert queued and all(d["retry_pending"] for d in queued)
    assert any(d["status"] == "failed" for d in r["deliveries"])
    assert all(d["kind"] == "alert" for d in r["deliveries"])
    codes = {c for (c,) in db.execute("SELECT error_code FROM notification_deliveries")}
    assert codes == {"EXPO_HTTP_503", "EXPO_UNCONFIRMED", "EXPO_DEADLINE"}

    monkeypatch.setattr(expo_push.ExpoSender, "_post", lambda _, path, payload, **_kw: [{"id": "t", "status": "ok"}])
    counts = Notifier(db_url, expo_push.ExpoSender()).run_once(clock.now)
    assert counts["alert_sent"] == len(queued)
    assert db.execute("SELECT count(*) FROM notification_deliveries WHERE kind = 're_alert'").fetchone()[0] == len(queued)
