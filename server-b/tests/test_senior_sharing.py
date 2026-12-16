"""어르신 공유 범위 조회·변경 (#41, GET/PATCH /senior/sharing). 시연 사용자: u_123 어르신, u_789 보호자."""

import psycopg
from psycopg.rows import dict_row
from test_guardian_reports import detail, report

from connect import sharing
from connect.users import load_user

OFF = {"granted": False, "decided_at": None}


def get(client, user_id="u_123"):
    return client.get("/senior/sharing", params={"user_id": user_id})


def put(client, sharing, user_id="u_123"):
    return client.patch("/senior/sharing", json={"user_id": user_id, "sharing": sharing})


def events(db):
    return db.execute("SELECT consent_type, action, actor_id FROM consent_events ORDER BY id").fetchall()


def test_기본값은_모두_꺼짐(client):
    res = get(client)
    assert res.status_code == 200, res.text
    assert res.json()["sharing"] == {k: OFF for k in ("share_schedule", "share_health", "share_mood", "emergency_alert")}


def test_켜고_끈_이력이_남음(client, db):
    assert put(client, {"share_health": True, "emergency_alert": True}).json()["sharing"]["share_health"]["granted"]
    put(client, {"share_health": True})  # 같은 값은 줄을 남기지 않음
    body = put(client, {"share_health": False}).json()["sharing"]
    assert body["share_health"]["granted"] is False and body["share_health"]["decided_at"]
    assert body["emergency_alert"]["granted"] is True
    assert [tuple(r) for r in events(db)] == [
        ("share_health", "grant", 123), ("emergency_alert", "grant", 123), ("share_health", "revoke", 123)]


def test_끈_항목은_보호자_G3에서_바로_사라짐(client, db):
    rid = report(db)
    put(client, {"share_mood": True, "share_schedule": True})
    assert set(detail(client, rid).json()["sections"]) == {"mood", "schedule"}
    put(client, {"share_mood": False})
    assert set(detail(client, rid).json()["sections"]) == {"schedule"}


def test_보호자는_보거나_바꿀_수_없음(client, db):
    assert get(client, "u_789").status_code == 403
    assert put(client, {"share_mood": True}, "u_789").status_code == 403
    assert events(db) == []


def test_잘못된_요청은_400이고_아무것도_안_바꿈(client, db):
    for bad in ({}, {"share_mood": "yes"}, {"location": True}, {"share_mood": True, "nope": False}):
        assert put(client, bad).status_code == 400
    assert events(db) == []


def test_latest_decision_uses_write_time(client, db_url):
    with psycopg.connect(db_url, row_factory=dict_row) as older:
        user = load_user(older, "u_123")
        assert put(client, {"share_health": True}).status_code == 200
        response = sharing.update(older, user, {"sharing": {"share_health": False}})
        assert response["sharing"]["share_health"]["granted"] is False
    assert get(client).json()["sharing"]["share_health"]["granted"] is False
