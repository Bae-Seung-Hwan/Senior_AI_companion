"""어르신 가입·프로필 (#39). 시연 사용자: u_123 어르신(김영자), u_789 보호자."""

import pytest
from test_auth import JWKS_URL, bearer, fake_jwks, token  # noqa: F401  (fake_jwks: autouse 픽스처)
from test_usage_users import AUTH

from conftest import make_client

YEOKSAM = "1168064000"


def error(res):
    return res.status_code, res.json()["error"]["code"]


@pytest.fixture
def regions(db):
    db.execute("INSERT INTO regions (code, name) VALUES (%s, '서울 강남구 역삼1동'), "
               "('1168065000', '서울 강남구 역삼2동'), ('2635051000', '부산 해운대구 우1동')", (YEOKSAM,))


@pytest.fixture
def prod(db, db_url, clock):
    with make_client(db_url, clock, dev=False, auth_jwks_url=JWKS_URL) as c:
        yield c


PROFILE = {"name": "이순자", "display_name": "순자 님", "birth_year": 1948, "region_code": YEOKSAM}


def test_토큰으로_가입하면_계정과_로그인이_이어짐(prod, db, regions):
    res = prod.post("/senior/signup", json=PROFILE, headers=bearer(token("sb-new")))
    assert res.status_code == 201, res.text
    body = res.json()
    assert body == {**PROFILE, "user_id": body["user_id"], "region_name": "서울 강남구 역삼1동"}
    uid = int(body["user_id"].removeprefix("u_"))
    assert db.execute("SELECT role FROM users WHERE id = %s", (uid,)).fetchone() == ("senior",)
    # 같은 토큰으로 바로 내 프로필을 봄
    assert prod.get("/senior/profile", headers=bearer(token("sb-new"))).json() == body


def test_같은_로그인으로_두_번_가입하면_409이고_계정이_늘지_않음(prod, db):
    assert prod.post("/senior/signup", json={"name": "이순자"}, headers=bearer(token("sb-new"))).status_code == 201
    before = db.execute("SELECT count(*) FROM users").fetchone()
    res = prod.post("/senior/signup", json={"name": "이순자"}, headers=bearer(token("sb-new")))
    assert error(res) == (409, "ALREADY_SIGNED_UP")
    assert db.execute("SELECT count(*) FROM users").fetchone() == before


def test_배포에서_토큰_없이는_가입_못함(prod):
    assert error(prod.post("/senior/signup", json={"name": "이순자"})) == (401, "UNAUTHORIZED")


def test_dev에서는_토큰_없이_가입하고_user_id로_씀(client):
    res = client.post("/senior/signup", json={"name": " 이순자 ", "display_name": ""})
    assert res.status_code == 201, res.text
    body = res.json()
    assert body == {"user_id": body["user_id"], "name": "이순자", "display_name": None, "birth_year": None,
                    "region_code": None, "region_name": None}
    assert client.get("/senior/profile", params={"user_id": body["user_id"]}).json() == body


@pytest.mark.parametrize("length", [19, 20])
def test_긴_이름의_기본_호칭으로_가입하고_수정할_수_있음(client, length):
    name = "가" * length
    res = client.post("/senior/signup", json={"name": name, "display_name": f"{name} 님"})
    assert res.status_code == 201, res.text
    assert res.json()["display_name"] == f"{name} 님"
    user_id = res.json()["user_id"]

    new_name = "나" * length
    res = client.put("/senior/profile", json={"user_id": user_id, "name": new_name, "display_name": f"{new_name} 님"})
    assert res.status_code == 200, res.text
    assert client.get(f"/users/{user_id}", headers=AUTH).json()["display_name"] == f"{new_name} 님"


@pytest.mark.parametrize("bad", [
    {},
    {"name": "   "},
    {"name": 3},
    {"name": "가" * 21},
    {"name": "이순자", "display_name": "가" * 21},
    {"name": "가" * 20, "display_name": f"{'나' * 20} 님"},
    {"name": "이순자", "birth_year": 1899},
    {"name": "이순자", "birth_year": 2027},  # 테스트 시각은 2026년
    {"name": "이순자", "birth_year": "1948"},
    {"name": "이순자", "birth_year": True},
    {"name": "이순자", "region_code": "0000000000"},
    {"name": "이순자", "region_code": 1168064000},
])
def test_틀린_값은_400(client, regions, bad):
    assert error(client.post("/senior/signup", json=bad)) == (400, "INVALID_REQUEST")
    assert error(client.put("/senior/profile", json={**bad, "user_id": "u_123"})) == (400, "INVALID_REQUEST")


def test_프로필_수정은_통째로_바꾸고_명세_7_updated_at에_반영(client, regions, db, clock):
    db.execute("UPDATE users SET created_at = '2026-11-20T18:00:00+09:00', birth_year = 1950")
    db.execute("UPDATE user_preferences SET updated_at = '2026-11-20T19:00:00+09:00'")
    db.execute("UPDATE guardian_links SET linked_at = '2026-11-20T19:02:00+09:00'")
    assert client.get("/senior/profile", params={"user_id": "u_123"}).json() == {
        "user_id": "u_123", "name": "김영자", "display_name": "김영자 님", "birth_year": 1950,
        "region_code": None, "region_name": None}

    res = client.put("/senior/profile", json={"user_id": "u_123", "name": "김영자", "display_name": "영자 씨",
                                              "region_code": YEOKSAM})
    assert res.json() == {"user_id": "u_123", "name": "김영자", "display_name": "영자 씨", "birth_year": None,
                          "region_code": YEOKSAM, "region_name": "서울 강남구 역삼1동"}
    user = client.get("/users/u_123", headers=AUTH).json()
    assert (user["display_name"], user["area_name"]) == ("영자 씨", "서울 강남구")
    assert user["updated_at"] == "2026-12-03T10:00:00+09:00"


def test_보호자는_어르신_프로필_API를_못씀(client):
    assert error(client.get("/senior/profile", params={"user_id": "u_789"})) == (403, "NOT_SENIOR")
    assert error(client.put("/senior/profile", json={"user_id": "u_789", "name": "박지은"})) == (403, "NOT_SENIOR")


def test_토큰이_있으면_프로필도_토큰의_사용자(prod, db):
    db.execute("INSERT INTO auth_identities (user_id, provider, provider_uid) VALUES (123, 'supabase', 'sb-123')")
    res = prod.put("/senior/profile", json={"user_id": "u_999", "name": "김영자"}, headers=bearer(token("sb-123")))
    assert res.json()["user_id"] == "u_123"
    assert error(prod.get("/senior/profile", params={"user_id": "u_123"})) == (401, "UNAUTHORIZED")


def test_동네_찾기(client, regions):
    assert client.get("/regions", params={"q": "역삼"}).json() == {"regions": [
        {"code": YEOKSAM, "name": "서울 강남구 역삼1동"},
        {"code": "1168065000", "name": "서울 강남구 역삼2동"}]}
    assert client.get("/regions", params={"q": "%"}).json() == {"regions": []}  # LIKE 기호로 보지 않음
    assert error(client.get("/regions", params={"q": " "})) == (400, "INVALID_REQUEST")
    assert error(client.get("/regions", params={"q": "가" * 21})) == (400, "INVALID_REQUEST")
