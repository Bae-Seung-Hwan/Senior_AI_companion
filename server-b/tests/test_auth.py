"""앱 로그인 토큰 (#4). 시연 사용자: u_123 어르신, u_789 보호자."""

import time
import uuid

import jwt
import pytest

from conftest import make_client

SECRET = "test-jwt-secret-at-least-32-bytes-long!!"


def token(sub="sb-123", *, secret=SECRET, aud="authenticated", exp=None, **extra):
    claims = {"sub": sub, "aud": aud, "exp": exp or int(time.time()) + 3600, **extra}
    return jwt.encode(claims, secret, algorithm="HS256")


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def error(res):
    return res.status_code, res.json()["error"]["code"]


@pytest.fixture
def prod(db, db_url, clock):
    db.execute("INSERT INTO auth_identities (user_id, provider, provider_uid) VALUES "
               "(123, 'supabase', 'sb-123'), (789, 'supabase', 'sb-789')")
    with make_client(db_url, clock, dev=False, auth_jwt_secret=SECRET) as c:
        yield c


def test_토큰의_사용자로_앱_API가_열림(prod):
    assert prod.get("/senior/todos", headers=bearer(token())).status_code == 200
    assert prod.get("/guardian/seniors", headers=bearer(token("sb-789"))).status_code == 200


def test_토큰이_있으면_user_id는_무시(prod):
    # 남의 user_id를 넣어도 토큰 주인(어르신 u_123)으로 봄 → 보호자 API는 403이 아니라 어르신이라 막힘
    res = prod.get("/guardian/seniors", params={"user_id": "u_789"}, headers=bearer(token()))
    assert res.status_code == 403, res.text


def test_POST_본문의_user_id도_무시(prod):
    res = prod.post("/senior/todos", json={"request_id": str(uuid.uuid4()), "user_id": "u_789",
                                           "kind": "task", "title": "병원", "date": "2026-12-04", "time": "10:00",
                                           "time_hint": None, "repeat": None, "original_text": "말", "source": {}}, headers=bearer(token()))
    assert res.status_code == 201, res.text


@pytest.mark.parametrize("bad", [
    token(secret="other-secret-at-least-32-bytes-long!!!"),
    token(exp=int(time.time()) - 10),
    token(aud="anon"),
    jwt.encode({"aud": "authenticated", "exp": int(time.time()) + 60}, SECRET, algorithm="HS256"),  # sub 없음
    token(sub="sb-unknown"),  # 가입(auth_identities) 안 됨
    "not-a-jwt",
])
def test_틀린_토큰은_401(prod, bad):
    assert error(prod.get("/senior/todos", headers=bearer(bad))) == (401, "UNAUTHORIZED")


def test_alg_none은_401(prod):
    t = jwt.encode({"sub": "sb-123", "aud": "authenticated", "exp": int(time.time()) + 60}, None, algorithm="none")
    assert error(prod.get("/senior/todos", headers=bearer(t))) == (401, "UNAUTHORIZED")


def test_배포에서_토큰_없이_user_id만이면_401(prod):
    assert error(prod.get("/senior/todos", params={"user_id": "u_123"})) == (401, "UNAUTHORIZED")


def test_비밀값이_없으면_토큰도_401(db, db_url, clock):
    with make_client(db_url, clock, dev=False) as c:
        assert error(c.get("/senior/todos", headers=bearer(token()))) == (401, "UNAUTHORIZED")


def test_dev에서는_여전히_user_id를_믿음(client):
    assert client.get("/senior/todos", params={"user_id": "u_123"}).status_code == 200


def test_탈퇴한_사용자의_토큰은_404(prod, db):
    db.execute("UPDATE users SET deleted_at = now() WHERE id = 123")
    assert error(prod.get("/senior/todos", headers=bearer(token()))) == (404, "USER_NOT_FOUND")
