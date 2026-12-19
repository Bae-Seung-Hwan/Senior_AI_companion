"""앱 로그인 토큰 (#4). 시연 사용자: u_123 어르신, u_789 보호자."""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from conftest import make_client
from connect import auth, main

JWKS_URL = "https://auth.test/.well-known/jwks.json"
KEY = ec.generate_private_key(ec.SECP256R1())
OTHER = ec.generate_private_key(ec.SECP256R1())


def jwk(private, kid):
    return {**jwt.algorithms.ECAlgorithm.to_jwk(private.public_key(), as_dict=True), "kid": kid, "alg": "ES256"}


def token(sub="sb-123", *, key=KEY, kid="k1", aud="authenticated", exp=None, iat=None, alg="ES256"):
    claims = {"sub": sub, "aud": aud, "exp": exp or int(time.time()) + 3600}
    if iat is not None:
        claims["iat"] = iat
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


@pytest.fixture(autouse=True)
def fake_jwks(monkeypatch):
    """Auth 서버의 JWKS 대신 테스트 키. 진짜 PyJWKClient가 kid로 키를 고르는 길은 그대로 탐."""
    auth._cached_jwks.cache_clear()
    keys = {"keys": [jwk(KEY, "k1")]}
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda self: keys)
    yield keys
    auth._cached_jwks.cache_clear()


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def error(res):
    return res.status_code, res.json()["error"]["code"]


@pytest.fixture
def prod(db, db_url, clock):
    db.execute("INSERT INTO auth_identities (user_id, provider, provider_uid) VALUES "
               "(123, 'supabase', 'sb-123'), (789, 'supabase', 'sb-789')")
    with make_client(db_url, clock, dev=False, auth_jwks_url=JWKS_URL) as c:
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


@pytest.mark.parametrize(("path", "subject", "other_user"), [
    ("/senior/interests", "sb-123", "u_789"),
    ("/senior/sharing", "sb-123", "u_789"),
    ("/guardian/preferences", "sb-789", "u_123"),
    ("/senior/reports", "sb-123", "u_789"),
    ("/senior/meetups", "sb-123", "u_789"),
    ("/guardian/seniors/u_123/reports", "sb-789", "u_123"),
])
def test_app_routes_use_token_identity(prod, path, subject, other_user):
    params = {"user_id": other_user}
    assert error(prod.get(path, params=params)) == (401, "UNAUTHORIZED")
    res = prod.get(path, params=params, headers=bearer(token(subject)))
    assert res.status_code == 200, res.text


@pytest.mark.parametrize("path", ["/senior/meetups", "/senior/meetups/mt_999/join", "/senior/meetups/mt_999/leave"])
def test_모임_POST도_토큰의_어르신으로(prod, path):
    # 보호자 u_789를 넣어도 토큰 주인(어르신 u_123)으로 봄 → 403이 아니라 다음 검사까지 감
    body = {"user_id": "u_789"}
    assert error(prod.post(path, json=body)) == (401, "UNAUTHORIZED")
    res = prod.post(path, json=body, headers=bearer(token()))
    assert res.status_code in (400, 404), res.text


def test_어르신_요약_상세도_토큰의_사용자로(prod, db):
    from test_guardian_reports import report
    rid = report(db, "2026-12-02", status=None, brief="요약")
    params = {"user_id": "u_789"}
    assert error(prod.get(f"/senior/reports/{rid}", params=params)) == (401, "UNAUTHORIZED")
    res = prod.get(f"/senior/reports/{rid}", params=params, headers=bearer(token("sb-123")))
    assert res.status_code == 200, res.text


def test_푸시_토큰_등록도_토큰의_보호자로(prod, db):
    body = {"user_id": "u_123", "platform": "android", "token": "ExpoPushToken[auth]"}
    assert error(prod.put("/guardian/push-token", json=body)) == (401, "UNAUTHORIZED")
    assert prod.put("/guardian/push-token", json=body, headers=bearer(token("sb-789"))).json() == {"registered": True}
    assert db.execute("SELECT user_id FROM push_tokens").fetchall() == [(789,)]


@pytest.mark.parametrize("bad", [
    token(key=OTHER),  # 다른 키로 서명
    token(kid="k-unknown"),  # JWKS에 없는 키
    token(exp=int(time.time()) - 120),
    token(aud="anon"),
    jwt.encode({"aud": "authenticated", "exp": int(time.time()) + 60}, KEY, algorithm="ES256",
               headers={"kid": "k1"}),  # sub 없음
    jwt.encode({"sub": "sb-123", "aud": "authenticated", "exp": int(time.time()) + 60}, "x" * 32,
               algorithm="HS256", headers={"kid": "k1"}),  # ES256만 받음
    token(sub="sb-unknown"),  # 가입(auth_identities) 안 됨
    "not-a-jwt",
])
def test_틀린_토큰은_401(prod, bad):
    assert error(prod.get("/senior/todos", headers=bearer(bad))) == (401, "UNAUTHORIZED")


def test_alg_none은_401(prod):
    t = jwt.encode({"sub": "sb-123", "aud": "authenticated", "exp": int(time.time()) + 60}, None, algorithm="none",
                   headers={"kid": "k1"})
    assert error(prod.get("/senior/todos", headers=bearer(t))) == (401, "UNAUTHORIZED")


def test_배포에서_토큰_없이_user_id만이면_401(prod):
    assert error(prod.get("/senior/todos", params={"user_id": "u_123"})) == (401, "UNAUTHORIZED")


def test_JWKS_주소가_없으면_토큰도_401(db, db_url, clock):
    with make_client(db_url, clock, dev=False) as c:
        assert error(c.get("/senior/todos", headers=bearer(token()))) == (401, "UNAUTHORIZED")


def test_dev에서는_여전히_user_id를_믿음(client):
    assert client.get("/senior/todos", params={"user_id": "u_123"}, headers=bearer(token())).status_code == 200


def test_탈퇴한_사용자의_토큰은_404(prod, db):
    db.execute("UPDATE users SET deleted_at = now() WHERE id = 123")
    assert error(prod.get("/senior/todos", headers=bearer(token()))) == (404, "USER_NOT_FOUND")


def test_key_rotation_after_refresh_interval(prod, fake_jwks, monkeypatch):
    now = 100.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    assert prod.get("/senior/todos", headers=bearer(token())).status_code == 200
    fake_jwks["keys"] = [jwk(OTHER, "k2")]
    rotated = bearer(token(key=OTHER, kid="k2"))
    assert error(prod.get("/senior/todos", headers=rotated)) == (401, "UNAUTHORIZED")
    now += auth.JWKS_REFRESH_INTERVAL
    assert prod.get("/senior/todos", headers=rotated).status_code == 200
    assert error(prod.get("/senior/todos", headers=bearer(token()))) == (401, "UNAUTHORIZED")


@pytest.mark.parametrize("scenario", ["cold", "rotated", "expired"])
def test_concurrent_requests_wait_for_jwks_refresh(prod, fake_jwks, monkeypatch, scenario):
    now = 100.0
    refresh_started = Event()
    finish_refresh = Event()
    concurrent_lookup = Event()
    fetches = 0

    def fetch(self):
        nonlocal fetches
        fetches += 1
        if fetches == (1 if scenario == "cold" else 2):
            refresh_started.set()
            assert finish_refresh.wait(timeout=5)
        return fake_jwks

    def lookup_time():
        if refresh_started.is_set():
            concurrent_lookup.set()
        return now

    monkeypatch.setattr(auth, "monotonic", lookup_time)
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch)
    headers = bearer(token())
    if scenario != "cold":
        assert prod.get("/senior/todos", headers=headers).status_code == 200
        if scenario == "rotated":
            now += auth.JWKS_REFRESH_INTERVAL
            fake_jwks["keys"] = [jwk(OTHER, "k2")]
            headers = bearer(token(key=OTHER, kid="k2"))
        else:
            now += auth.JWKS_TTL

    with ThreadPoolExecutor(max_workers=2) as requests:
        refreshing = requests.submit(prod.get, "/senior/todos", headers=headers)
        try:
            assert refresh_started.wait(timeout=5)
            concurrent = requests.submit(prod.get, "/senior/todos", headers=headers)
            assert concurrent_lookup.wait(timeout=5)
            with pytest.raises(TimeoutError):
                concurrent.result(timeout=0.2)
        finally:
            finish_refresh.set()
        assert refreshing.result(timeout=5).status_code == 200
        assert concurrent.result(timeout=5).status_code == 200
    assert fetches == (1 if scenario == "cold" else 2)


def test_expired_jwks_remains_usable_for_known_keys_during_refresh_failure(prod, fake_jwks, monkeypatch):
    now = 100.0
    healthy = True
    fetches = 0

    def fetch(self):
        nonlocal fetches
        fetches += 1
        if not healthy:
            raise jwt.PyJWKClientConnectionError("down")
        return fake_jwks

    monkeypatch.setattr(auth, "monotonic", lambda: now)
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch)
    headers = bearer(token())
    assert prod.get("/senior/todos", headers=headers).status_code == 200

    healthy = False
    now += auth.JWKS_TTL
    assert prod.get("/senior/todos", headers=headers).status_code == 200
    assert prod.get("/senior/todos", headers=headers).status_code == 200
    assert error(prod.get("/senior/todos", headers=bearer(token(key=OTHER)))) == (401, "UNAUTHORIZED")
    unknown = bearer(token(kid="unknown"))
    assert error(prod.get("/senior/todos", headers=unknown)) == (503, "AUTH_UNAVAILABLE")
    assert fetches == 2

    now += auth.JWKS_STALE_TTL - 1
    assert prod.get("/senior/todos", headers=headers).status_code == 200
    assert fetches == 3
    now += 1
    assert error(prod.get("/senior/todos", headers=headers)) == (503, "AUTH_UNAVAILABLE")
    assert fetches == 3

    healthy = True
    fake_jwks["keys"] = [jwk(OTHER, "k2")]
    now += auth.JWKS_REFRESH_INTERVAL
    rotated = bearer(token(key=OTHER, kid="k2"))
    assert prod.get("/senior/todos", headers=rotated).status_code == 200
    assert error(prod.get("/senior/todos", headers=headers)) == (401, "UNAUTHORIZED")
    assert fetches == 4


def test_small_clock_skew_is_allowed(prod):
    assert prod.get("/senior/todos", headers=bearer(token(iat=int(time.time()) + 5))).status_code == 200


@pytest.mark.parametrize("jwks_response", [
    jwt.PyJWKClientConnectionError("down"),
    json.JSONDecodeError("not JSON", "", 0),
    {"keys": []},
    {"keys": [{"kid": "k1"}]},
])
def test_jwks_failure_returns_503_before_db(clock, monkeypatch, jwks_response):
    def fail_connect(*args, **kwargs):
        pytest.fail("JWKS failure should not open a database connection")

    fetches = 0

    def fetch(self):
        nonlocal fetches
        fetches += 1
        if isinstance(jwks_response, Exception):
            raise jwks_response
        return jwks_response

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch)
    monkeypatch.setattr(main.psycopg, "connect", fail_connect)
    with make_client("postgresql://unused.invalid/test", clock, dev=False, auth_jwks_url=JWKS_URL) as c:
        headers = bearer(token())
        assert error(c.get("/senior/todos", headers=headers)) == (503, "AUTH_UNAVAILABLE")
        assert error(c.get("/senior/todos", headers=headers)) == (503, "AUTH_UNAVAILABLE")
        assert fetches == 1


def test_missing_credentials_return_401_before_db(clock, monkeypatch):
    def fail_connect(*args, **kwargs):
        pytest.fail("Missing credentials should not open a database connection")

    monkeypatch.setattr(main.psycopg, "connect", fail_connect)
    with make_client("postgresql://unused.invalid/test", clock, dev=False, auth_jwks_url=JWKS_URL) as c:
        assert error(c.get("/guardian/seniors")) == (401, "UNAUTHORIZED")
