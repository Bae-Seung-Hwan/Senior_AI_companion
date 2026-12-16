"""명세 2 관심사 반영 (#53)."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import psycopg
import pytest
from psycopg.rows import dict_row

from conftest import KST, SERVER_KEY
from connect import interests
from connect.users import User

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}


def item(name, mid="m_1"):
    return {"name": name, "original_text": f"요즘 {name} 해요",
            "source": {"conversation_id": "c_1", "message_id": mid}}


def post(client, *names, rid=None, user_id="u_123"):
    body = {"request_id": rid or str(uuid.uuid4()), "user_id": user_id, "interests": [item(n) for n in names]}
    return client.post("/interests", json=body, headers=AUTH)


@pytest.mark.parametrize("first_write", ["add", "remove"])
def test_concurrent_writes_wait_for_same_senior(db, db_url, clock, first_write):
    user = User(123, "senior", KST)
    db.row_factory = dict_row

    def add(conn, *names):
        return interests.add(conn, user, {
            "request_id": str(uuid.uuid4()), "interests": [item(name) for name in names],
        }, clock.now)

    if first_write == "remove":
        add(db, "등산")

    with (
        psycopg.connect(db_url, autocommit=True, row_factory=dict_row) as other,
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        other.execute("SET statement_timeout = '10s'")
        with db.transaction():
            if first_write == "add":
                add(db, "등산", "바둑")
            else:
                interests.remove(db, user, "등산", clock.now)
            second = executor.submit(add, other, "바둑", "등산")
            deadline = monotonic() + 5
            waiting = False
            while monotonic() < deadline:
                waiting = db.execute(
                    "SELECT EXISTS (SELECT FROM pg_locks WHERE pid = %s"
                    " AND locktype = 'advisory' AND NOT granted) AS waiting",
                    (other.info.backend_pid,),
                ).fetchone()["waiting"]
                if waiting or second.done():
                    break
                sleep(0.01)
            assert waiting

        status, response = second.result(timeout=10)
    assert status == 200
    if first_write == "add":
        assert response["results"] == [
            {"name": "바둑", "status": "already_exists"}, {"name": "등산", "status": "already_exists"},
        ]
    else:
        assert response["results"] == [
            {"name": "바둑", "status": "added"}, {"name": "등산", "status": "recently_removed"},
        ]


def test_추가하고_같은_이름은_already_exists(client):
    r = post(client, " 등산 ", "노래교실", "등산")
    assert r.status_code == 200
    body = r.json()
    assert body["results"] == [{"name": "등산", "status": "added"}, {"name": "노래교실", "status": "added"},
                               {"name": "등산", "status": "already_exists"}]
    assert [i["name"] for i in body["interests"]] == ["등산", "노래교실"]
    assert body["interests"][0]["source"] == "voice"
    assert "original_text" not in body["interests"][0]  # A에게는 돌려주지 않음


def test_같은_request_id는_처음_결과(client):
    rid = str(uuid.uuid4())
    first = post(client, "등산", rid=rid).json()
    again = post(client, "등산", rid=rid).json()
    assert again["results"] == first["results"] == [{"name": "등산", "status": "added"}]


def test_지운_이름은_90일_동안_다시_넣지_않음(client, clock):
    post(client, "등산")
    r = client.get("/senior/interests", params={"user_id": "u_123"})
    assert r.json()["interests"][0]["original_text"] == "요즘 등산 해요"
    r = client.delete("/senior/interests", params={"user_id": "u_123", "name": "등산"})
    assert r.status_code == 200 and r.json()["interests"] == []
    assert post(client, "등산").json()["results"] == [{"name": "등산", "status": "recently_removed"}]
    clock.set(2027, 3, 10, 10, 0)  # 97일 뒤
    assert post(client, "등산").json()["results"] == [{"name": "등산", "status": "added"}]


def test_없는_이름_지우기는_404(client):
    r = client.delete("/senior/interests", params={"user_id": "u_123", "name": "바둑"})
    assert r.status_code == 404


def test_검사(client):
    assert post(client).json()["error"]["code"] == "TOO_MANY_INTERESTS"
    assert post(client, *"가나다라마바").json()["error"]["code"] == "TOO_MANY_INTERESTS"
    assert post(client, "가" * 21).json()["error"]["code"] == "INVALID_INTEREST_NAME"
    assert post(client, "  ").json()["error"]["code"] == "INVALID_INTEREST_NAME"
    assert post(client, "등산", "가" * 21).status_code == 400
    assert client.get("/senior/interests", params={"user_id": "u_123"}).json()["interests"] == []  # 일부만 저장 안 됨
    assert post(client, "등산", user_id="u_789").status_code == 403  # 보호자
    r = client.post("/interests", json={"request_id": str(uuid.uuid4()), "user_id": "u_123",
                                        "interests": [item("등산")]})
    assert r.status_code == 401  # 서버 키 없음


def test_request_id를_다른_사용자가_쓰면_400(client, db):
    rid = str(uuid.uuid4())
    post(client, "등산", rid=rid)
    db.execute("UPDATE users SET role = 'senior' WHERE id = 789")
    assert post(client, "등산", rid=rid, user_id="u_789").status_code == 400
