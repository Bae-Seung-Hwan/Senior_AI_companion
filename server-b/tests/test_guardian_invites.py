"""보호자 초대·연결·해제 (#40). 시연 사용자: u_123 어르신(김영자), u_789 보호자(딸)."""

from datetime import timedelta

import pytest
from test_auth import JWKS_URL, bearer, fake_jwks, token  # noqa: F401  (fake_jwks: autouse 픽스처)

from conftest import make_client


def error(res):
    return res.status_code, res.json()["error"]["code"]


def invite(client, user_id="u_123", **body):
    res = client.post("/senior/guardian-invites", json={"user_id": user_id, **body})
    assert res.status_code == 201, res.text
    return res.json()


def accept(client, code, **body):
    return client.post("/guardian/invites/accept", json={"code": code, **body})


def linked(db, senior_id=123):
    return [r[0] for r in db.execute(
        "SELECT guardian_id FROM guardian_links WHERE senior_id = %s AND status = 'active' ORDER BY linked_at, id",
        (senior_id,),
    ).fetchall()]


@pytest.fixture
def senior2(db):
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (555, 'senior', '박정호')")


def test_초대_코드는_8자이고_72시간_뒤_만료(client, clock):
    body = invite(client, relation=" 아들 ")
    assert len(body["code"]) == 8 and body["code"].isalnum() and body["code"].isupper()
    assert body["relation"] == "아들"
    assert body["expires_at"] == (clock.now + timedelta(hours=72)).isoformat()
    assert body["code"] != invite(client)["code"]


def test_수락하면_보호자_가입하고_초대한_어르신과_연결(client, db, clock):
    code = invite(client, relation="아들")["code"]
    res = accept(client, code.lower()[:4] + "-" + code[4:], name="김민수", phone="010-1111-2222")
    assert res.status_code == 201, res.text
    body = res.json()
    assert body == {"guardian_id": body["guardian_id"], "senior_id": "u_123", "senior_name": "김영자 님",
                    "relation": "아들", "linked_at": clock.now.isoformat()}  # 어르신 시간대 (+09:00)
    gid = int(body["guardian_id"].removeprefix("u_"))
    assert db.execute("SELECT role, name, phone FROM users WHERE id = %s", (gid,)).fetchone() == (
        "guardian", "김민수", "+821011112222")
    assert sorted(linked(db)) == [789, gid]  # 보호자 여러 명 (시드 연결은 실제 지금 시각이라 순서는 안 봄)
    # 새 보호자가 바로 어르신을 봄 (G1)
    seniors = client.get("/guardian/seniors", params={"user_id": body["guardian_id"]}).json()["seniors"]
    assert [s["senior_id"] for s in seniors] == ["u_123"]


def test_코드는_한_번만(client, db):
    code = invite(client)["code"]
    assert accept(client, code, name="김민수").status_code == 201
    users = db.execute("SELECT count(*) FROM users").fetchone()
    assert error(accept(client, code, name="이수진")) == (409, "INVITE_USED")
    assert db.execute("SELECT count(*) FROM users").fetchone() == users  # 실패하면 계정을 만들지 않음


def test_만료된_코드는_410(client, db, clock):
    code = invite(client)["code"]
    clock.now += timedelta(hours=72)
    assert error(accept(client, code, name="김민수")) == (410, "INVITE_EXPIRED")
    assert linked(db) == [789]


def test_없는_코드와_빈_코드(client):
    assert error(accept(client, "ZZZZ2222", name="김민수")) == (404, "INVITE_NOT_FOUND")
    assert error(accept(client, " ", name="김민수")) == (400, "INVALID_REQUEST")
    assert error(client.post("/guardian/invites/accept", json={"name": "김민수"})) == (400, "INVALID_REQUEST")


def test_탈퇴한_어르신의_코드는_없는_코드(client, db):
    code = invite(client)["code"]
    db.execute("UPDATE users SET deleted_at = now() WHERE id = 123")
    assert error(accept(client, code, name="김민수")) == (404, "INVITE_NOT_FOUND")


def test_새_가입은_이름이_필요하고_번호를_확인(client, db):
    code = invite(client)["code"]
    assert error(accept(client, code)) == (400, "INVALID_REQUEST")
    assert error(accept(client, code, name="김민수", phone="12")) == (400, "INVALID_REQUEST")
    # 실패한 요청은 코드를 쓰지 않음
    assert accept(client, code, name="김민수", phone="").status_code == 201


def test_기존_보호자가_다른_어르신의_초대를_수락(client, db, senior2):
    code = invite(client, "u_555", relation="딸")["code"]
    body = accept(client, code, user_id="u_789").json()
    assert (body["guardian_id"], body["senior_id"], body["senior_name"]) == ("u_789", "u_555", "박정호 님")
    assert linked(db, 555) == [789] and linked(db) == [789]


def test_연결할_어르신은_코드로만_정함(client, db, senior2):
    # 본문에 다른 어르신을 적어도 초대한 어르신에게만 붙음
    code = invite(client, "u_555")["code"]
    body = accept(client, code, name="김민수", senior_id="u_123").json()
    assert body["senior_id"] == "u_555"
    assert linked(db) == [789]


def test_이미_연결된_보호자는_409이고_코드는_남음(client, db):
    code = invite(client)["code"]
    assert error(accept(client, code, user_id="u_789")) == (409, "ALREADY_LINKED")
    assert db.execute("SELECT used_at FROM guardian_invites WHERE code = %s", (code,)).fetchone() == (None,)


def test_어르신_계정은_수락_못함_보호자는_초대_못함(client, db, senior2):
    code = invite(client)["code"]
    assert error(accept(client, code, user_id="u_555")) == (403, "NOT_GUARDIAN")
    assert error(client.post("/senior/guardian-invites", json={"user_id": "u_789"})) == (403, "NOT_SENIOR")


def test_끊으면_보호자가_요약_알림을_바로_못_봄(client, db, clock):
    # 연결된 동안에는 보임
    assert client.get("/guardian/seniors", params={"user_id": "u_789"}).json()["seniors"] != []
    res = client.delete("/senior/guardians/u_789", params={"user_id": "u_123"})
    assert res.status_code == 200, res.text
    assert res.json() == {"guardians": []}
    row = db.execute("SELECT status, revoked_by FROM guardian_links WHERE guardian_id = 789").fetchone()
    assert row == ("revoked", 123)
    assert client.get("/guardian/seniors", params={"user_id": "u_789"}).json() == {"seniors": []}
    for path in ("/guardian/seniors/u_123/reports", "/guardian/seniors/u_123/alerts"):
        res = client.get(path, params={"user_id": "u_789"})
        assert res.status_code == 404 or res.json() in ({"reports": []}, {"alerts": []}), (path, res.text)
    # 다시 끊으면 404, 다시 초대해서 수락하면 새로 연결
    assert error(client.delete("/senior/guardians/u_789", params={"user_id": "u_123"})) == (404, "NOT_FOUND")
    assert accept(client, invite(client)["code"], user_id="u_789").status_code == 201
    assert linked(db) == [789]


def test_다른_어르신의_보호자는_못_끊음(client, db, senior2):
    assert error(client.delete("/senior/guardians/u_789", params={"user_id": "u_555"})) == (404, "NOT_FOUND")
    assert error(client.delete("/senior/guardians/abc", params={"user_id": "u_123"})) == (404, "NOT_FOUND")
    assert linked(db) == [789]


@pytest.fixture
def prod(db, db_url, clock):
    with make_client(db_url, clock, dev=False, auth_jwks_url=JWKS_URL) as c:
        yield c


def test_토큰으로_수락하면_로그인이_보호자_계정에_이어짐(prod, db):
    db.execute("INSERT INTO auth_identities (user_id, provider, provider_uid) VALUES (123, 'supabase', 'sb-senior')")
    code = prod.post("/senior/guardian-invites", json={}, headers=bearer(token("sb-senior"))).json()["code"]
    # 본문의 user_id(어르신)는 쓰지 않음
    res = prod.post("/guardian/invites/accept", json={"code": code, "name": "김민수", "user_id": "u_123"},
                    headers=bearer(token("sb-child")))
    assert res.status_code == 201, res.text
    gid = res.json()["guardian_id"]
    assert prod.get("/guardian/seniors", headers=bearer(token("sb-child"))).json()["seniors"][0]["senior_id"] == "u_123"
    # 같은 로그인으로 다른 초대를 받으면 그 보호자 계정 그대로
    db.execute("INSERT INTO users (id, role, name) OVERRIDING SYSTEM VALUE VALUES (555, 'senior', '박정호')")
    db.execute("INSERT INTO auth_identities (user_id, provider, provider_uid) VALUES (555, 'supabase', 'sb-s2')")
    code2 = prod.post("/senior/guardian-invites", json={}, headers=bearer(token("sb-s2"))).json()["code"]
    res = prod.post("/guardian/invites/accept", json={"code": code2}, headers=bearer(token("sb-child")))
    assert res.json()["guardian_id"] == gid


def test_배포에서_토큰_없이는_못함(prod):
    assert error(prod.post("/guardian/invites/accept", json={"code": "ZZZZ2222", "name": "김민수"})) == (
        401, "UNAUTHORIZED")
    assert error(prod.post("/senior/guardian-invites", json={"user_id": "u_123"})) == (401, "UNAUTHORIZED")
