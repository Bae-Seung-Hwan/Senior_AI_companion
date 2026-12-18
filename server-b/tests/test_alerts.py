"""긴급 알림 (명세 4, #49). 지금 시각은 2026-12-03 목요일 오전 10시. 시연 사용자: u_123 어르신, u_789 보호자(딸).

보호자의 방해 금지 시간은 기본 22:00~07:00.
"""

import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import LockNotAvailable

from conftest import KST, SERVER_KEY
from connect import alerts as alerts_module
from connect import config as config_module
from connect.config import Settings
from connect.ids import from_ref
from connect.main import create_app, get_now
from connect.notifier import Notifier, Push, SendResult

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}
SCAM = "아들이 휴대폰이 고장 났다고 문자로 급하게 300만원만 보내달래요."


class FakeSender:
    def __init__(self, needs_tokens=False, fail=None):
        self.needs_tokens = needs_tokens
        self.fail = fail
        self.pushes: list[Push] = []

    def send(self, push):
        self.pushes.append(push)
        return SendResult(ok=False, error_code=self.fail) if self.fail else SendResult(ok=True, provider_message_id="x")


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def push_client(db, db_url, clock, sender, monkeypatch):
    """폰에 실제로 보내는 발송기가 있다고 치고 가짜 발송기를 붙인 서버."""
    monkeypatch.setattr(config_module, "DELIVERING", frozenset({"off"}))
    app = create_app(Settings(database_url=db_url, dev=True, server_key=SERVER_KEY), sender=sender)
    app.dependency_overrides[get_now] = lambda: clock.now
    with TestClient(app) as c:
        yield c


def at(*args):
    return datetime(*args, tzinfo=KST)


def post(client, **over):
    b = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "type": "fraud", "severity": "high",
         "reason": "가족을 사칭해 급하게 송금을 요구하는 메신저 피싱 의심",
         "evidence": {"text": SCAM, "conversation_id": "c_456", "message_id": "m_801"},
         "user_response": "pending", "detected_at": "2026-12-03T10:00:00+09:00", **over}
    return client.post("/alerts", json=b, headers=AUTH)


def created(client, **over):
    res = post(client, **over)
    assert res.status_code == 202, res.text
    return res.json()


def patch(client, alert_id, choice, **over):
    b = {"request_id": str(uuid.uuid4()), "user_response": choice, "responded_at": "2026-12-03T10:00:30+09:00",
         **over}
    return client.patch(f"/alerts/{alert_id}", json=b, headers=AUTH)


def kinds(resp):
    return [(d["kind"], d["priority"], d["status"]) for d in resp["deliveries"]]


def error(res):
    return res.status_code, res.json()["error"]["code"]


# ─── 4-1 ─────────────────────────────────


def test_발송기가_없으면_보냈다고_하지_않음(client, db):
    # 지금 배포 상태 (Expo 푸시 #50 전). A는 alert 줄이 전부 failed면 응급일 때 119 직접 안내
    r = created(client)
    assert r["alert_id"].startswith("al_") and r["severity"] == "high"
    assert r["deliveries"] == [{"guardian_id": "u_789", "channel": "push", "kind": "alert", "priority": "urgent",
                                "status": "failed", "scheduled_at": None}]
    code = db.execute("SELECT error_code FROM notification_deliveries").fetchone()[0]
    assert code == "NO_PUSH_SENDER"


def test_high는_바로_긴급_푸시_그리고_5분_뒤_재알림(push_client, sender):
    r = created(push_client)
    assert kinds(r) == [("alert", "urgent", "sent"), ("re_alert", "urgent", "queued")]
    assert r["deliveries"][1]["scheduled_at"] == "2026-12-03T10:05:00+09:00"
    [p] = sender.pushes
    assert (p.user_id, p.title, p.body) == (789, "김영자 님 · 사기 의심", "감지 시각 12월 3일 오전 10시")
    assert p.urgent and SCAM not in p.body
    assert p.data == {"type": "guardian_alert", "alert_id": r["alert_id"], "senior_id": "u_123", "kind": "alert"}


def test_응급_푸시는_잠금_화면에_호칭과_읽는_형식의_감지시각을_표시(push_client, sender, clock):
    clock.set(2026, 12, 3, 14, 5)
    created(push_client, type="emergency", reason="화장실에서 넘어지셨는데 견딜 만하다고 하심",
            detected_at="2026-12-03T05:05:00+00:00")
    assert (sender.pushes[0].title, sender.pushes[0].body) == ("김영자 님 · 응급", "감지 시각 12월 3일 오후 2시 5분")


def test_high는_밤에도_바로_보냄(push_client, sender, clock):
    clock.set(2026, 12, 3, 23, 30)
    r = created(push_client, detected_at="2026-12-03T23:30:00+09:00")
    assert kinds(r)[0] == ("alert", "urgent", "sent")


def test_medium은_보호자의_방해_금지_시간이면_아침까지(push_client, sender, clock, db_url):
    clock.set(2026, 12, 3, 23, 30)
    r = created(push_client, severity="medium", detected_at="2026-12-03T23:30:00+09:00")
    assert kinds(r) == [("alert", "normal", "queued")]
    assert r["deliveries"][0]["scheduled_at"] == "2026-12-04T07:00:00+09:00"
    assert sender.pushes == []
    notifier = Notifier(db_url, sender)
    assert notifier.run_once(at(2026, 12, 4, 6, 59))["alert_sent"] == 0
    assert notifier.run_once(at(2026, 12, 4, 7, 0, 20))["alert_sent"] == 1
    assert sender.pushes[0].title == "김영자 님 · 사기 의심"


def test_medium은_낮에는_바로_일반_푸시_재알림_없음(push_client):
    assert kinds(created(push_client, severity="medium")) == [("alert", "normal", "sent")]


def test_같은_request_id는_새로_만들지도_보내지도_않음(push_client, sender):
    rid = str(uuid.uuid4())
    first = created(push_client, request_id=rid)
    again = post(push_client, request_id=rid, reason="다른 내용")
    assert again.status_code == 202 and again.json() == first
    assert len(sender.pushes) == 1


def test_같은_request_id를_다른_사용자로_보내면_400(client, db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (124, 'senior', '이순자')")
    rid = str(uuid.uuid4())
    created(client, request_id=rid)
    assert error(post(client, request_id=rid, user_id="u_124")) == (400, "INVALID_REQUEST")


def test_보호자가_없으면_deliveries가_비어_있음(client, db):
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert created(client)["deliveries"] == []


def test_보호자가_여럿이면_모두에게(push_client, sender, db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '박민수')")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, 790)")
    r = created(push_client)
    assert {d["guardian_id"] for d in r["deliveries"] if d["kind"] == "alert"} == {"u_789", "u_790"}
    assert sorted(p.user_id for p in sender.pushes) == [789, 790]


def test_보호자는_연결한_순서로_GET_senior_guardians와_같음(push_client, sender, db):
    # 나중에 들어온 줄(id가 큼)이라도 linked_at이 이르면 먼저 (#104 A 리뷰)
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '박민수')")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id, linked_at)"
               " SELECT 123, 790, linked_at - interval '3 days' FROM guardian_links WHERE guardian_id = 789")
    r = created(push_client)
    assert [d["guardian_id"] for d in r["deliveries"] if d["kind"] == "alert"] == ["u_790", "u_789"]
    assert [p.user_id for p in sender.pushes] == [790, 789]


def test_푸시_토큰이_없으면_failed(db, db_url, clock, monkeypatch):
    monkeypatch.setattr(config_module, "DELIVERING", frozenset({"off"}))
    app = create_app(Settings(database_url=db_url, dev=True, server_key=SERVER_KEY),
                     sender=FakeSender(needs_tokens=True))
    app.dependency_overrides[get_now] = lambda: clock.now
    with TestClient(app) as c:
        r = created(c)
    assert kinds(r) == [("alert", "urgent", "failed")]  # 재알림도 걸지 않음


def test_처음부터_선택을_알고_보내면_규칙을_먼저_적용(push_client, sender):
    # 응급 + 무응답 → high (가장 위험한 상황). "다시"는 붙이지 않음 (보호자가 받은 적이 없어서)
    r = created(push_client, type="emergency", severity="medium", user_response="no_response")
    assert r["severity"] == "high" and kinds(r)[0] == ("alert", "urgent", "sent")
    assert sender.pushes[0].body == "감지 시각 12월 3일 오전 10시"
    assert error(patch(push_client, r["alert_id"], "dismissed")) == (409, "ALREADY_RESPONDED")


@pytest.mark.parametrize("over, code", [
    ({"request_id": "x"}, "INVALID_REQUEST"),
    ({"type": "fire"}, "INVALID_REQUEST"),
    ({"severity": "critical"}, "INVALID_REQUEST"),
    ({"reason": " "}, "INVALID_REQUEST"),
    ({"evidence": {"text": ""}}, "INVALID_REQUEST"),
    ({"evidence": None}, "INVALID_REQUEST"),
    ({"user_response": "maybe"}, "INVALID_REQUEST"),
    ({"detected_at": "2026-12-03T10:00:00"}, "INVALID_REQUEST"),  # 시간대 없음
    ({"stage": "acute"}, "INVALID_REQUEST"),  # 사기에는 없는 stage
])
def test_4_1_형식_오류는_400(client, over, code):
    assert error(post(client, **over)) == (400, code)


def test_4_1_선택_필드_category_stage는_받음(client):
    created(client, category="investment", stage="about_to_act")


def test_4_1_사용자_오류와_서버_키(client):
    assert error(post(client, user_id="u_999")) == (404, "USER_NOT_FOUND")
    assert error(post(client, user_id="u_789")) == (403, "NOT_SENIOR")
    res = client.post("/alerts", json={}, headers={"Authorization": "Bearer wrong"})
    assert error(res) == (401, "UNAUTHORIZED")


# ─── 4-2 ─────────────────────────────────


def test_사기에_괜찮아요면_medium으로_재알림_취소_후속_푸시(push_client, sender):
    r = created(push_client)
    out = patch(push_client, r["alert_id"], "dismissed")
    assert out.status_code == 200
    body = out.json()
    assert body["severity"] == "medium"
    assert kinds(body) == [("alert", "urgent", "sent"), ("re_alert", "urgent", "canceled"),
                           ("follow_up", "normal", "sent")]
    follow_up = sender.pushes[-1]
    assert (follow_up.title, follow_up.body) == ("김영자 님 · 이전 알림에 어르신 응답이 있어요", "감지 시각 12월 3일 오전 10시")
    assert follow_up.data == {
        "type": "guardian_alert", "alert_id": r["alert_id"], "senior_id": "u_123", "kind": "follow_up",
    }
    assert not follow_up.urgent


def test_응급에_괜찮아요는_낮추지_않음(push_client, sender):
    r = created(push_client, type="emergency")
    body = patch(push_client, r["alert_id"], "dismissed").json()
    assert body["severity"] == "high"
    assert kinds(body) == [("alert", "urgent", "sent"), ("re_alert", "urgent", "queued"),
                           ("follow_up", "normal", "sent")]
    assert (sender.pushes[-1].title, sender.pushes[-1].body) == ("김영자 님 · 이전 알림에 안심 소식이 있어요", "감지 시각 12월 3일 오전 10시")


def test_응급_무응답이면_high로_올려_다시_보냄(push_client, sender):
    r = created(push_client, type="emergency", severity="medium")
    body = patch(push_client, r["alert_id"], "no_response").json()
    assert body["severity"] == "high"
    assert kinds(body) == [("alert", "normal", "sent"), ("alert", "urgent", "sent"), ("re_alert", "urgent", "queued")]
    assert (sender.pushes[-1].title, sender.pushes[-1].body) == ("김영자 님 · 응급 · 다시 알림", "감지 시각 12월 3일 오전 10시")


def test_밤에_올리면_기다리던_처음_알림을_취소하고_다시를_붙이지_않음(push_client, sender, clock, db_url):
    clock.set(2026, 12, 3, 23, 0)
    r = created(push_client, type="emergency", severity="medium", detected_at="2026-12-03T23:00:00+09:00")
    assert kinds(r) == [("alert", "normal", "queued")]
    body = patch(push_client, r["alert_id"], "no_response", responded_at="2026-12-03T23:00:30+09:00").json()
    assert kinds(body) == [("alert", "normal", "canceled"), ("alert", "urgent", "sent"),
                           ("re_alert", "urgent", "queued")]
    assert (sender.pushes[-1].title, sender.pushes[-1].body) == ("김영자 님 · 응급", "감지 시각 12월 3일 오후 11시")
    # 아침에 medium 푸시가 뒤늦게 가지 않음
    Notifier(db_url, sender).run_once(at(2026, 12, 4, 7, 0, 10))
    assert len(sender.pushes) == 1


def test_그_밖의_선택은_severity를_그대로(push_client):
    r = created(push_client)
    body = patch(push_client, r["alert_id"], "guardian_check_requested").json()
    assert body["severity"] == "high" and kinds(body) == kinds(r)


def test_109_상담_전화도_severity를_그대로(push_client, db):
    # #109: 마음이 힘든 응급에서 109를 고르면 4-2에 helpline_requested. 재알림도 그대로 (보호자도 알아야 함)
    r = created(push_client, type="emergency", severity="high")
    body = patch(push_client, r["alert_id"], "helpline_requested").json()
    assert body["severity"] == "high" and kinds(body) == kinds(r)
    row = db.execute(
        "SELECT user_response FROM alerts WHERE id = %s", (from_ref("al", r["alert_id"]),)
    ).fetchone()
    assert row[0] == "helpline_requested"


def test_4_2_같은_request_id와_오류(push_client, sender):
    r = created(push_client)
    rid = str(uuid.uuid4())
    first = patch(push_client, r["alert_id"], "dismissed", request_id=rid).json()
    again = patch(push_client, r["alert_id"], "dismissed", request_id=rid)
    assert again.status_code == 200 and again.json() == first
    assert len(sender.pushes) == 2  # 처음 알림 + 후속 푸시 한 번
    assert error(patch(push_client, r["alert_id"], "no_response")) == (409, "ALREADY_RESPONDED")
    other = created(push_client)
    assert error(patch(push_client, other["alert_id"], "dismissed", request_id=rid)) == (400, "INVALID_REQUEST")
    assert error(patch(push_client, other["alert_id"], "pending")) == (400, "INVALID_REQUEST")
    assert error(patch(push_client, other["alert_id"], "dismissed", responded_at="어제")) == (400, "INVALID_REQUEST")
    assert error(patch(push_client, "al_999", "dismissed")) == (404, "NOT_FOUND")
    assert error(patch(push_client, "t_1", "dismissed")) == (404, "NOT_FOUND")


# ─── 기다리던 줄 (알림 스레드) ─────────────


def test_안_열어_보면_5분_뒤_재알림(push_client, sender, db_url):
    created(push_client)
    notifier = Notifier(db_url, sender)
    assert notifier.run_once(at(2026, 12, 3, 10, 4, 50))["alert_sent"] == 0
    assert notifier.run_once(at(2026, 12, 3, 10, 5, 10))["alert_sent"] == 1
    assert (sender.pushes[-1].data["kind"], sender.pushes[-1].body) == (
        "re_alert", "감지 시각 12월 3일 오전 10시")
    assert notifier.run_once(at(2026, 12, 3, 10, 20))["alert_sent"] == 0  # 재알림은 한 번


def test_올린_뒤의_재알림도_다시_문구(push_client, sender, db_url):
    r = created(push_client, type="emergency", severity="medium")
    patch(push_client, r["alert_id"], "no_response")
    Notifier(db_url, sender).run_once(at(2026, 12, 3, 10, 5, 10))
    assert (sender.pushes[-1].title, sender.pushes[-1].body) == ("김영자 님 · 응급 · 다시 알림", "감지 시각 12월 3일 오전 10시")


def test_retried_escalation_keeps_repeat_title(push_client, sender, db_url, clock):
    r = created(push_client, type="emergency", severity="medium")
    sender.fail = "EXPO_HTTP_503"
    deliveries = patch(push_client, r["alert_id"], "no_response").json()["deliveries"]
    assert deliveries[-1]["retry_pending"] is True

    sender.fail = None
    assert Notifier(db_url, sender).run_once(clock.now)["alert_sent"] == 1
    assert sender.pushes[-1].title.endswith(" · 다시 알림")


def test_transient_prepare_failure_keeps_alert_queued(push_client, sender, db_url, db, monkeypatch):
    created(push_client)
    notifier = Notifier(db_url, sender)

    def locked(*_args):
        raise LockNotAvailable()

    with monkeypatch.context() as patcher:
        patcher.setattr(alerts_module, "_build", locked)
        assert notifier.run_once(at(2026, 12, 3, 10, 5, 10))["alert_failed"] == 0
    assert db.execute("SELECT status FROM notification_deliveries WHERE kind = 're_alert'").fetchone() == ("queued",)
    assert notifier.run_once(at(2026, 12, 3, 10, 5, 40))["alert_sent"] == 1


def test_너무_늦은_재알림과_연결이_끊긴_보호자는_버림(push_client, sender, db_url, db):
    created(push_client)
    notifier = Notifier(db_url, sender)
    assert notifier.run_once(at(2026, 12, 3, 11, 0))["alert_dropped"] == 1  # 서버가 꺼져 있다가 55분 늦게
    created(push_client)
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert notifier.run_once(at(2026, 12, 3, 10, 5, 10))["alert_dropped"] == 1
    assert len(sender.pushes) == 2  # 처음 알림 두 개만


def test_준비하다_오류가_난_줄은_failed로_남겨_되풀이하지_않음(push_client, sender, db_url, db, monkeypatch):
    created(push_client)
    notifier = Notifier(db_url, sender)

    def broken(*_args):
        raise RuntimeError("db")

    monkeypatch.setattr(alerts_module, "_build", broken)
    assert notifier.run_once(at(2026, 12, 3, 10, 5, 10))["alert_failed"] == 1
    assert db.execute("SELECT status, error_code FROM notification_deliveries WHERE kind = 're_alert'").fetchone() == (
        "failed", "PREPARE_ERROR")
    assert notifier.run_once(at(2026, 12, 3, 10, 5, 40))["alert_failed"] == 0


# ─── 보호자 앱 (G4·G5) ───────────────────


def guardian_get(client, alert_id, user="u_789"):
    return client.get(f"/guardian/alerts/{alert_id}", params={"user_id": user})


def opened(client, alert_id, user="u_789"):
    return client.post(f"/guardian/alerts/{alert_id}/opened", json={"user_id": user})


def test_G5_상세는_근거_발화를_동의했을_때만(push_client, db):
    db.execute("UPDATE users SET phone = '+821012345678' WHERE id = 123")
    r = created(push_client)
    d = guardian_get(push_client, r["alert_id"]).json()
    assert {k: d[k] for k in ("alert_id", "senior_id", "senior_name", "type", "severity", "user_response",
                              "phone", "emergency_alert_consent", "evidence", "opened_at", "category")} == {
        "alert_id": r["alert_id"], "senior_id": "u_123", "senior_name": "김영자 님", "type": "fraud",
        "severity": "high", "user_response": "pending", "phone": "+821012345678",
        "emergency_alert_consent": False, "evidence": None, "opened_at": None, "category": None}
    assert d["detected_at"] == "2026-12-03T10:00:00+09:00"
    assert [x["kind"] for x in d["deliveries"]] == ["alert", "re_alert"]
    db.execute("INSERT INTO consent_events (user_id, consent_type, action, actor_id)"
               " VALUES (123, 'emergency_alert', 'grant', 123)")
    d = guardian_get(push_client, r["alert_id"]).json()
    assert d["emergency_alert_consent"] is True and d["evidence"]["text"] == SCAM


def test_G5_상세는_아무것도_바꾸지_않음(push_client, db):
    r = created(push_client)
    guardian_get(push_client, r["alert_id"])
    assert db.execute("SELECT count(*) FROM notification_deliveries WHERE status = 'queued'").fetchone()[0] == 1


def test_연결된_보호자만_볼_수_있음(push_client, db):
    r = created(push_client)
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '남')")
    assert error(guardian_get(push_client, r["alert_id"], "u_790")) == (404, "NOT_FOUND")
    assert error(opened(push_client, r["alert_id"], "u_790")) == (404, "NOT_FOUND")
    assert error(guardian_get(push_client, r["alert_id"], "u_123")) == (403, "NOT_GUARDIAN")
    assert error(guardian_get(push_client, "al_999")) == (404, "NOT_FOUND")
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert error(guardian_get(push_client, r["alert_id"])) == (404, "NOT_FOUND")


def test_현재_연결_기간에_발송_대상인_알림만_보임(push_client, db):
    before_link = created(push_client)["alert_id"]
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '아들')")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, 790)")
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now() WHERE guardian_id = 789")
    during_gap = created(push_client)["alert_id"]
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, 789)")
    visible = created(push_client)["alert_id"]
    not_addressed = created(push_client)["alert_id"]
    db.execute("DELETE FROM notification_deliveries WHERE subject_type = 'alert' AND subject_id = %s AND recipient_id = 789",
               (from_ref("al", not_addressed),))

    for user, hidden, expected in (
        ("u_789", [before_link, during_gap, not_addressed], [visible]),
        ("u_790", [before_link], [not_addressed, visible, during_gap]),
    ):
        for path in ("/guardian/alerts", "/guardian/seniors/u_123/alerts"):
            res = push_client.get(path, params={"user_id": user})
            assert res.status_code == 200
            assert [row["alert_id"] for row in res.json()["alerts"]] == expected
        for aid in hidden:
            assert error(guardian_get(push_client, aid, user)) == (404, "NOT_FOUND")
            assert error(opened(push_client, aid, user)) == (404, "NOT_FOUND")
        assert guardian_get(push_client, visible, user).status_code == 200
        assert opened(push_client, visible, user).status_code == 200


def test_다시_연결해도_지난_알림의_재알림과_후속_푸시를_보내지_않음(push_client, db, db_url, sender):
    aid = created(push_client)["alert_id"]
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now() WHERE guardian_id = 789")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, 789)")
    assert Notifier(db_url, sender).run_once(at(2026, 12, 3, 10, 5, 10))["alert_sent"] == 0
    res = patch(push_client, aid, "dismissed")
    assert res.status_code == 200
    assert [d["kind"] for d in res.json()["deliveries"]] == ["alert", "re_alert"]
    assert len(sender.pushes) == 1


def test_열어_보면_재알림을_취소하고_처음_연_시각을_남김(push_client, sender, clock, db_url):
    r = created(push_client)
    clock.set(2026, 12, 3, 10, 2)
    first = opened(push_client, r["alert_id"]).json()
    assert first == {"alert_id": r["alert_id"], "opened_at": "2026-12-03T10:02:00+09:00"}
    d = guardian_get(push_client, r["alert_id"]).json()
    assert [(x["kind"], x["status"]) for x in d["deliveries"]] == [("alert", "sent"), ("re_alert", "canceled")]
    assert Notifier(db_url, sender).run_once(at(2026, 12, 3, 10, 5, 10))["alert_sent"] == 0
    clock.set(2026, 12, 3, 10, 30)
    assert opened(push_client, r["alert_id"]).json()["opened_at"] == "2026-12-03T10:02:00+09:00"  # 처음 시각 그대로


def test_밤에_미룬_알림을_먼저_열면_아침에_안_보냄(push_client, sender, clock, db_url):
    clock.set(2026, 12, 3, 23, 0)
    r = created(push_client, severity="medium", detected_at="2026-12-03T23:00:00+09:00")
    opened(push_client, r["alert_id"])
    assert Notifier(db_url, sender).run_once(at(2026, 12, 4, 7, 0, 10))["alert_sent"] == 0


def test_G4_목록은_연결된_어르신의_알림_최근_것부터(push_client, clock):
    a = created(push_client)
    clock.set(2026, 12, 3, 11, 0)
    b = created(push_client, type="emergency", detected_at="2026-12-03T11:00:00+09:00")
    opened(push_client, a["alert_id"])
    res = push_client.get("/guardian/alerts", params={"user_id": "u_789"}).json()["alerts"]
    assert [x["alert_id"] for x in res] == [b["alert_id"], a["alert_id"]]
    assert res[1]["opened_at"] == "2026-12-03T11:00:00+09:00" and res[0]["opened_at"] is None
    g4 = push_client.get("/guardian/seniors/u_123/alerts", params={"user_id": "u_789"}).json()["alerts"]
    assert [x["alert_id"] for x in g4] == [b["alert_id"], a["alert_id"]]
    assert push_client.get("/guardian/seniors/u_124/alerts", params={"user_id": "u_789"}).json() == {"alerts": []}
