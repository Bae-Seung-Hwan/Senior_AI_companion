"""보호자 앱 G1: 연결된 어르신 목록 + 호칭·번호 (#51, GET /guardian/seniors).

시연 사용자: u_123 어르신 "김영자 님", u_789 보호자 "지은 님" (딸로 연결).
"""

from datetime import datetime, timedelta

from conftest import KST


def seniors(client, user_id="u_789"):
    res = client.get("/guardian/seniors", params={"user_id": user_id})
    assert res.status_code == 200, res.text
    return res.json()["seniors"]


def add_senior(db, uid, *, name="이순자", display_name=None, phone=None, linked_at=None, deleted=False):
    db.execute(
        "INSERT INTO users (id, role, name, display_name, phone, deleted_at) OVERRIDING SYSTEM VALUE "
        "VALUES (%s, 'senior', %s, %s, %s, CASE WHEN %s THEN now() END)",
        (uid, name, display_name, phone, deleted),
    )
    db.execute(
        "INSERT INTO guardian_links (senior_id, guardian_id, relation, linked_at) VALUES (%s, 789, '딸', %s)",
        (uid, linked_at or datetime(2026, 12, 1, 9, tzinfo=KST)),
    )


def test_어르신_호칭과_번호(client, db):
    db.execute("UPDATE users SET phone = '+821098765432' WHERE id = 123")
    assert seniors(client) == [
        {"senior_id": "u_123", "senior_name": "김영자 님", "phone": "+821098765432"},
    ]


def test_번호가_없으면_null(client):
    # 시연 시드의 어르신은 번호가 없음 (소셜 가입이면 비어 있을 수 있음). 앱은 버튼을 두고 누르면 안내
    assert seniors(client)[0]["phone"] is None


def test_호칭이_없으면_이름_님_빈_번호는_null(client, db):
    db.execute("UPDATE users SET display_name = '  ', phone = '' WHERE id = 123")
    s = seniors(client)[0]
    assert (s["senior_name"], s["phone"]) == ("김영자 님", None)


def test_연결한_순서대로(client, db):
    first = db.execute("SELECT linked_at FROM guardian_links WHERE senior_id = 123").fetchone()[0]
    add_senior(db, 201, linked_at=first - timedelta(days=1))
    add_senior(db, 202, name="박영수", linked_at=first + timedelta(days=1))
    assert [s["senior_id"] for s in seniors(client)] == ["u_201", "u_123", "u_202"]
    assert seniors(client)[0]["senior_name"] == "이순자 님"


def test_해제한_연결과_탈퇴한_어르신은_뺌(client, db):
    add_senior(db, 201, deleted=True)
    add_senior(db, 202)
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now() WHERE senior_id = 202")
    assert [s["senior_id"] for s in seniors(client)] == ["u_123"]


def test_어르신_계정은_403(client):
    res = client.get("/guardian/seniors", params={"user_id": "u_123"})
    assert (res.status_code, res.json()["error"]["code"]) == (403, "NOT_GUARDIAN")


def test_연결된_어르신이_없으면_빈_목록(client, db):
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert seniors(client) == []
