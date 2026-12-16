import pytest
from test_guardian_reports import SECTIONS, consent, error, report
from test_guardian_reports import detail as guardian_detail
from test_report_delivery import Sender, paid, second_guardian, set_time, tick
from test_reports import send

from conftest import make_client

PATH = "/senior/reports"
PRIVATE = dict.fromkeys(SECTIONS, "private")


def detail(client, rid, user_id="u_123"):
    return client.get(f"{PATH}/{rid}", params={"user_id": user_id})


def test_list_includes_unsent_and_excludes_other_users(client, db):
    assert client.get(PATH, params={"user_id": "u_123"}).json() == {"reports": []}
    old = report(db, "2026-12-01", status=None, brief="짧은 요약")
    new = report(db, "2026-12-02", status="scheduled", brief="최근 요약")
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (124, 'senior', '다른 어르신')")
    foreign = db.execute(
        "INSERT INTO daily_reports (user_id, date, brief, mood_level, generated_at)"
        " VALUES (124, '2026-12-03', '다른 요약', 'good', now()) RETURNING id",
    ).fetchone()[0]
    assert client.get(PATH, params={"user_id": "u_123"}).json() == {"reports": [
        {"report_id": new, "date": "2026-12-02", "brief": "최근 요약"},
        {"report_id": old, "date": "2026-12-01", "brief": "짧은 요약"},
    ]}
    for ref in (f"r_{foreign}", "r_9999", "u_123"):
        assert error(detail(client, ref)) == (404, "NOT_FOUND")


def test_role_and_dev_gate(client, db_url, clock):
    for path in (PATH, f"{PATH}/r_1"):
        assert error(client.get(path, params={"user_id": "u_789"})) == (403, "NOT_SENIOR")
        assert error(client.get(path)) == (400, "INVALID_REQUEST")
        with make_client(db_url, clock, dev=False) as prod:
            assert error(prod.get(path, params={"user_id": "u_123"})) == (401, "UNAUTHORIZED")


def test_list_cursor_uses_exclusive_date_and_only_own_reports(client, db):
    old = report(db, day="2026-12-01", status=None)
    middle = report(db, day="2026-12-02", status=None)
    recent = report(db, day="2026-12-04", status=None)
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (124, 'senior', '다른 어르신')")
    db.execute(
        "INSERT INTO daily_reports (user_id, date, brief, mood_level, generated_at)"
        " VALUES (124, '2026-12-03', '다른 요약', 'good', now())",
    )
    params = {"user_id": "u_123", "limit": 2}
    page = client.get(PATH, params=params).json()
    assert [r["report_id"] for r in page["reports"]] == [recent, middle]
    assert page["next_before"] == "2026-12-02"
    last_page = client.get(PATH, params={**params, "before": page["next_before"]}).json()
    assert [r["report_id"] for r in last_page["reports"]] == [old]
    assert "next_before" not in last_page


def test_list_default_window_is_bounded(client, db):
    db.execute(
        "INSERT INTO daily_reports (user_id, date, brief, mood_level, generated_at)"
        " SELECT 123, DATE '2026-01-01' + n, '요약', 'good', now() FROM generate_series(0, 60) AS n",
    )
    page = client.get(PATH, params={"user_id": "u_123"}).json()
    assert len(page["reports"]) == 60
    assert page["reports"][-1]["date"] == page["next_before"] == "2026-01-02"


@pytest.mark.parametrize("query", [{"limit": 0}, {"limit": 101}, {"before": "2026-02-30"}])
def test_list_rejects_invalid_page_parameters(client, query):
    assert error(client.get(PATH, params={"user_id": "u_123", **query})) == (400, "INVALID_REQUEST")


@pytest.mark.parametrize("status", ["queued", "scheduled"])
def test_pending_details_and_read_only(client, db, status):
    rid = report(db, status=status, brief="하루 요약")
    consent(db, "schedule")
    consent(db, "mood")
    res = detail(client, rid)
    assert res.status_code == 200, res.text
    assert res.json() == {
        "report_id": rid, "date": "2026-12-02", "brief": "하루 요약",
        "sections": SECTIONS, "completed_todos": 2,
        "shared": {"schedule": "pending", "health": "private", "mood": "pending"},
        "guardian_label": "딸",
    }
    client.get(PATH, params={"user_id": "u_123"})
    assert db.execute("SELECT status, opened_at FROM notification_deliveries").fetchone() == (status, None)


def test_guardian_label_fallbacks_and_no_active_guardian(client, db):
    rid = report(db, sections={"schedule": "산책하셨어요.", "health": "  "}, stats="{}")
    db.execute("UPDATE guardian_links SET relation = ' '")
    assert detail(client, rid).json()["guardian_label"] == "지은 님"
    db.execute("UPDATE users SET display_name = NULL WHERE id = 789")
    assert detail(client, rid).json()["guardian_label"] == "박지은 님"
    db.execute("UPDATE users SET name = ' ' WHERE id = 789")
    body = detail(client, rid).json()
    assert body["guardian_label"] == "보호자"
    assert body["shared"] == PRIVATE
    second_guardian(db)
    assert detail(client, rid).json()["guardian_label"] == "가족"
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now() WHERE guardian_id = 789")
    db.execute("UPDATE users SET deleted_at = now() WHERE role = 'guardian' AND id <> 789")
    body = detail(client, rid).json()
    assert body["guardian_label"] is body["shared"] is body["completed_todos"] is None
    assert body["sections"] == {"schedule": "산책하셨어요."}


def test_delivery_snapshots_match_g3_for_each_guardian(client, db, db_url):
    paid(db)
    other = second_guardian(db)
    set_time(client, "21:50", other)
    consent(db, "schedule")
    rid = send(client, date="2026-12-03").json()["report_id"]
    sender = Sender()
    assert tick(db_url, sender, 3, 21)["report_sent"] == 1
    consent(db, "health")
    assert detail(client, rid).json()["shared"] == {
        "schedule": "delivered", "health": "pending", "mood": "private",
    }
    assert tick(db_url, sender, 3, 21, 50)["report_sent"] == 1
    consent(db, "schedule", "revoke")
    consent(db, "mood")
    shared = detail(client, rid).json()["shared"]
    visible = set(guardian_detail(client, rid).json()["sections"])
    visible.update(guardian_detail(client, rid, other).json()["sections"])
    assert {n for n, state in shared.items() if state == "delivered"} == visible == {"health"}
    assert shared == {**PRIVATE, "health": "delivered"}
    assert db.execute("SELECT count(*) FROM notification_deliveries WHERE opened_at IS NOT NULL").fetchone() == (0,)


def test_no_push_token_still_shares_the_same_sections_as_g3(client, db, db_url):
    class TokenRequiredSender(Sender):
        needs_tokens = True

    paid(db)
    consent(db, "schedule")
    rid = send(client, date="2026-12-03").json()["report_id"]
    assert detail(client, rid).json()["shared"] == {**PRIVATE, "schedule": "pending"}

    sender = TokenRequiredSender()
    assert tick(db_url, sender, 3, 21)["report_failed"] == 1
    assert sender.pushes == []
    assert db.execute("SELECT error_code, opened_at FROM notification_deliveries").fetchone() == ("NO_PUSH_TOKEN", None)

    consent(db, "health")
    assert detail(client, rid).json()["shared"] == {**PRIVATE, "schedule": "delivered"}
    assert set(guardian_detail(client, rid).json()["sections"]) == {"schedule"}
    consent(db, "schedule", "revoke")
    assert detail(client, rid).json()["shared"] == PRIVATE
    assert guardian_detail(client, rid).json()["sections"] == {}


@pytest.mark.parametrize("status", [None, "failed", "canceled", "sent"])
def test_missing_delivery_or_snapshot_does_not_imply_sharing(client, db, status):
    rid = report(db, status=status, scope=None)
    consent(db, "health")
    assert detail(client, rid).json()["shared"] == PRIVATE
    if status == "sent":
        assert guardian_detail(client, rid).json()["sections"] == {}


def test_opened_delivery_with_snapshot_matches_g3(client, db):
    rid = report(db, scope=("mood",))
    consent(db, "mood")
    consent(db, "health")
    db.execute("UPDATE notification_deliveries SET status = 'canceled', opened_at = now(), sent_at = NULL")
    assert detail(client, rid).json()["shared"] == {**PRIVATE, "mood": "delivered"}
    assert guardian_detail(client, rid).json()["sections"] == {"mood": SECTIONS["mood"]}
    db.execute("UPDATE notification_deliveries SET report_shared_sections = NULL")
    assert detail(client, rid).json()["shared"] == PRIVATE
    assert guardian_detail(client, rid).json()["sections"] == {}
