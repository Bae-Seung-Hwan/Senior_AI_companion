"""어르신 앱 보호자 목록 + 번호 (#103, GET /senior/guardians). 시연 사용자: u_123 어르신, u_789 보호자(딸)."""

from datetime import datetime, timedelta

from conftest import KST


def guardians(client, user_id="u_123"):
    res = client.get("/senior/guardians", params={"user_id": user_id})
    assert res.status_code == 200, res.text
    return res.json()["guardians"]


def add_guardian(db, uid, *, relation="아들", display_name=None, phone=None, linked_at=None, deleted=False):
    db.execute(
        "INSERT INTO users (id, role, name, display_name, phone, deleted_at) OVERRIDING SYSTEM VALUE "
        "VALUES (%s, 'guardian', '보호자', %s, %s, CASE WHEN %s THEN now() END)",
        (uid, display_name, phone, deleted),
    )
    db.execute(
        "INSERT INTO guardian_links (senior_id, guardian_id, relation, linked_at) VALUES (123, %s, %s, %s)",
        (uid, relation, linked_at or datetime(2026, 12, 1, 9, tzinfo=KST)),
    )


def test_보호자_이름과_번호(client, db):
    db.execute("UPDATE users SET phone = '+821012345678' WHERE id = 789")
    assert guardians(client) == [
        {"guardian_id": "u_789", "relation": "딸", "display_name": "지은 님", "phone": "+821012345678"},
    ]


def test_번호가_없으면_null(client):
    # 시연 시드의 보호자는 번호가 없음 (소셜 가입이면 비어 있을 수 있음). 앱은 버튼을 두고 누르면 안내
    assert guardians(client)[0]["phone"] is None


def test_빈_글자는_null(client, db):
    db.execute("UPDATE users SET phone = '  ' WHERE id = 789")
    db.execute("UPDATE guardian_links SET relation = '' WHERE guardian_id = 789")
    g = guardians(client)[0]
    assert (g["phone"], g["relation"]) == (None, None)


def test_호칭이_없으면_이름_님(client, db):
    # A가 "○○ 님께 전화할게요"라고 말할 이름이 있게. 어르신 호칭(alerts._senior_name)과 같은 규칙 (#104 A 리뷰)
    db.execute("UPDATE users SET display_name = NULL WHERE id = 789")
    assert guardians(client)[0]["display_name"] == "박지은 님"
    db.execute("UPDATE users SET display_name = '  ' WHERE id = 789")
    assert guardians(client)[0]["display_name"] == "박지은 님"


def test_연결한_순서대로(client, db):
    # 시드 연결(딸)은 지금 시각에 만들어짐 → 그보다 먼저 연결한 아들이 첫 번째
    first = db.execute("SELECT linked_at FROM guardian_links WHERE guardian_id = 789").fetchone()[0]
    add_guardian(db, 901, relation="아들", phone="+821011112222", linked_at=first - timedelta(days=3))
    add_guardian(db, 902, relation="며느리", linked_at=first + timedelta(days=1))
    assert [g["guardian_id"] for g in guardians(client)] == ["u_901", "u_789", "u_902"]


def test_해제한_연결과_탈퇴한_보호자는_뺌(client, db):
    add_guardian(db, 901, deleted=True)
    add_guardian(db, 902)
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now() WHERE guardian_id = 902")
    assert [g["guardian_id"] for g in guardians(client)] == ["u_789"]


def test_보호자가_없으면_빈_목록(client, db):
    db.execute("UPDATE guardian_links SET status = 'revoked', revoked_at = now()")
    assert guardians(client) == []


def test_다른_어르신의_보호자는_안_보임(client, db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (555, 'senior', '다른 어르신')")
    assert guardians(client, "u_555") == []


def test_보호자_계정은_403_없는_사용자는_404(client):
    res = client.get("/senior/guardians", params={"user_id": "u_789"})
    assert (res.status_code, res.json()["error"]["code"]) == (403, "NOT_SENIOR")
    res = client.get("/senior/guardians", params={"user_id": "u_404404"})
    assert (res.status_code, res.json()["error"]["code"]) == (404, "USER_NOT_FOUND")
    res = client.get("/senior/guardians")
    assert res.status_code == 400
