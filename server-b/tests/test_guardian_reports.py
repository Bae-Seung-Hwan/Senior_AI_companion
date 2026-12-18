"""보호자 앱 하루 요약 G2 목록·G3 상세·열어 봄 (#51, docs/screens/guardian.md G2·G3).

시연 사용자: u_123 어르신 "김영자 님", u_789 보호자 "지은 님" (딸로 연결). 지금 시각은 2026-12-03 오전 10시 (KST).
요약은 명세 3으로 받은 것처럼 SQL로 넣고, 보낸 것처럼 발송 줄을 sent로 바꿈 (보내기는 #52).
"""

from datetime import datetime, timedelta

from conftest import KST

SECTIONS = {"schedule": "오후에 치과에 다녀오셨어요.", "health": "무릎이 조금 쑤신다고 하셨어요.",
            "mood": "손주 이야기를 하시며 즐거워하셨어요."}


def report(db, day="2026-12-02", *, status="sent", guardian=789, brief="AI와 여섯 번 이야기를 나누셨어요.",
           sections=SECTIONS, stats='{"conversation_count": 6, "completed_todos": 2}',
           scope=("schedule", "health", "mood")) -> str:
    rid = db.execute(
        "INSERT INTO daily_reports (user_id, date, brief, section_schedule, section_health, section_mood, mood_level,"
        " stats, generated_at) VALUES (123, %s, %s, %s, %s, %s, 'good', %s, %s) RETURNING id",
        (day, brief, sections.get("schedule"), sections.get("health"), sections.get("mood"), stats,
         datetime(2026, 12, 2, 21, tzinfo=KST)),
    ).fetchone()[0]
    if status is not None:
        db.execute(
            "INSERT INTO notification_deliveries (recipient_id, channel, subject_type, subject_id, kind, status,"
            " scheduled_at, sent_at, report_shared_sections) VALUES (%s, 'push', 'daily_report', %s, 'report', %s,"
            " CASE WHEN %s = 'scheduled' THEN now() END, CASE WHEN %s = 'sent' THEN now() END, %s)",
            (guardian, rid, status, status, status, list(scope) if status == "sent" and scope is not None else None),
        )
    return f"r_{rid}"


def consent(db, kind, action="grant"):
    db.execute("INSERT INTO consent_events (user_id, consent_type, action, actor_id) VALUES (123, %s, %s, 123)",
               (f"share_{kind}", action))


def listing(client, user_id="u_789", senior="u_123"):
    res = client.get(f"/guardian/seniors/{senior}/reports", params={"user_id": user_id})
    assert res.status_code == 200, res.text
    return res.json()["reports"]


def detail(client, rid, user_id="u_789"):
    return client.get(f"/guardian/reports/{rid}", params={"user_id": user_id})


def opened(client, rid, user_id="u_789"):
    return client.post(f"/guardian/reports/{rid}/opened", json={"user_id": user_id})


def error(res):
    return res.status_code, res.json()["error"]["code"]


# ─── G2 목록 ─────────────────────────────


def test_목록은_날짜와_brief만_최근_것부터(client, db):
    old = report(db, "2026-11-30", brief="AI와 세 번 이야기를 나누셨어요.")
    new = report(db, "2026-12-02")
    assert listing(client) == [
        {"report_id": new, "date": "2026-12-02", "brief": "AI와 여섯 번 이야기를 나누셨어요.", "opened_at": None},
        {"report_id": old, "date": "2026-11-30", "brief": "AI와 세 번 이야기를 나누셨어요.", "opened_at": None},
    ]


def test_받은_요약만_보임(client, db):
    # 아직 안 보낸 요약(방해 금지 queued, 무료 주 1회 scheduled)은 안 보임 (#83 A 리뷰, guardian.md G2)
    sent = report(db, "2026-12-02")
    report(db, "2026-12-01", status="queued")
    report(db, "2026-11-30", status="scheduled")
    report(db, "2026-11-29", status=None)  # 그 보호자에게 줄이 없음 (연결하기 전 요약)
    assert [r["report_id"] for r in listing(client)] == [sent]


def test_다른_보호자에게만_간_요약은_안_보임(client, db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (790, 'guardian', '박민수')")
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id) VALUES (123, 790)")
    report(db, guardian=790)
    assert listing(client) == []


def test_연결이_끊기면_목록이_비고_상세는_404(client, db):
    rid = report(db)
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert listing(client) == []
    assert error(detail(client, rid)) == (404, "NOT_FOUND")
    assert error(opened(client, rid)) == (404, "NOT_FOUND")


def test_지금_연결되기_전과_끊긴_동안_받은_요약은_안_보임(client, db):
    # 긴급 알림(alerts._ACTIVE_ALERT_LINK)과 같은 규칙: 다시 이어도 연결 전·끊긴 동안 것은 안 보임 (PR #140 리뷰)
    t0 = datetime(2026, 11, 1, 9, tzinfo=KST)
    db.execute("UPDATE guardian_links SET linked_at = %s, status = 'revoked', revoked_at = %s",
               (t0, t0 + timedelta(days=1)))
    db.execute("INSERT INTO guardian_links (senior_id, guardian_id, relation, linked_at) VALUES (123, 789, '딸', %s)",
               (t0 + timedelta(days=2),))
    rids = {}
    for day, at in (("2026-10-31", t0 - timedelta(days=1)), ("2026-11-01", t0 + timedelta(hours=12)),
                    ("2026-11-02", t0 + timedelta(hours=36)), ("2026-11-03", t0 + timedelta(days=2, hours=1))):
        rids[day] = report(db, day)
        db.execute("UPDATE notification_deliveries SET created_at = %s WHERE subject_id = %s",
                   (at, int(rids[day][2:])))
    visible = rids.pop("2026-11-03")
    assert [r["report_id"] for r in listing(client)] == [visible]
    assert detail(client, visible).status_code == 200
    for rid in rids.values():
        assert error(detail(client, rid)) == (404, "NOT_FOUND")
        assert error(opened(client, rid)) == (404, "NOT_FOUND")


def test_없는_어르신이나_이상한_id는_빈_목록(client):
    assert listing(client, senior="u_999") == []
    assert listing(client, senior="x") == []


# ─── G3 상세 ─────────────────────────────


def test_상세는_공유한_항목만(client, db):
    rid = report(db)
    consent(db, "schedule")
    consent(db, "mood")
    res = detail(client, rid)
    assert res.status_code == 200, res.text
    assert res.json() == {
        "report_id": rid, "senior_id": "u_123", "senior_name": "김영자 님", "date": "2026-12-02",
        "brief": "AI와 여섯 번 이야기를 나누셨어요.",
        "sections": {"schedule": SECTIONS["schedule"], "mood": SECTIONS["mood"]},
        "stats": {"conversation_count": 6, "completed_todos": 2},
        "mood_level": "good", "opened_at": None,
    }


def test_공유하지_않으면_brief와_대화_횟수만(client, db):
    # 공유하지 않은 항목은 칸 자체가 없음 ("공유하지 않음"으로도 표시하지 않음, #51)
    rid = report(db)
    consent(db, "health")
    consent(db, "health", "revoke")  # 철회하면 지난 요약에서도 바로 사라짐
    body = detail(client, rid).json()
    assert (body["sections"], body["stats"], body["mood_level"]) == ({}, {"conversation_count": 6}, None)


def test_빈_section은_칸이_없음(client, db):
    rid = report(db, sections={"schedule": "  ", "health": None, "mood": "즐거워하셨어요."})
    for kind in ("schedule", "health", "mood"):
        consent(db, kind)
    assert detail(client, rid).json()["sections"] == {"mood": "즐거워하셨어요."}


def test_아직_안_받은_요약은_상세도_404(client, db):
    rid = report(db, status="queued")
    assert error(detail(client, rid)) == (404, "NOT_FOUND")


def test_상세는_아무것도_바꾸지_않음(client, db):
    rid = report(db)
    assert detail(client, rid).json()["opened_at"] is None
    assert db.execute("SELECT opened_at FROM notification_deliveries").fetchone()[0] is None


def test_보호자가_아니면_403_없는_요약은_404(client, db):
    rid = report(db)
    assert error(detail(client, rid, user_id="u_123")) == (403, "NOT_GUARDIAN")
    assert error(client.get("/guardian/seniors/u_123/reports", params={"user_id": "u_123"})) == (403, "NOT_GUARDIAN")
    assert error(detail(client, "r_999")) == (404, "NOT_FOUND")
    assert error(detail(client, "al_1")) == (404, "NOT_FOUND")


# ─── 열어 봄 ─────────────────────────────


def test_열면_opened_at을_남기고_다시_열어도_처음_시각(client, db, clock):
    rid = report(db)
    first = opened(client, rid)
    assert first.status_code == 200, first.text
    assert first.json() == {"report_id": rid, "opened_at": "2026-12-03T10:00:00+09:00"}
    clock.set(2026, 12, 3, 11, 0)
    assert opened(client, rid).json()["opened_at"] == "2026-12-03T10:00:00+09:00"
    assert listing(client)[0]["opened_at"] == "2026-12-03T10:00:00+09:00"
    assert detail(client, rid).json()["opened_at"] == "2026-12-03T10:00:00+09:00"


def test_열면_그_보호자의_안_보낸_줄은_취소(client, db):
    # 보낸 줄 하나 + 방해 금지로 미룬 줄 하나 (예: 다시 보내기). 열면 미룬 것은 안 보냄 (guardian.md "열어 본 기록")
    rid = report(db)
    db.execute(
        "INSERT INTO notification_deliveries (recipient_id, channel, subject_type, subject_id, kind, status)"
        " VALUES (789, 'push', 'daily_report', %s, 'report', 'queued')", (int(rid[2:]),))
    opened(client, rid)
    rows = db.execute("SELECT status, opened_at IS NOT NULL FROM notification_deliveries ORDER BY id").fetchall()
    assert rows == [("sent", True), ("canceled", True)]  # alerts.guardian_opened와 같이 (1) 취소 → (2) 빈 줄 모두에 시각
