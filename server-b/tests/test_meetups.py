"""모임 목록 조회(명세 5, #57) + 모임 만들기·참여·나가기(#54). 지금은 2026-12-03 목요일 오전 10시 (KST).

mock(tools/mocks/meetup_mock.py)의 seed_meetups와 같은 조건을 하나씩 둔다. u_123은 역삼1동, 관심사 서예·등산.
"""

import unicodedata

import pytest

from conftest import SERVER_KEY

AUTH = {"Authorization": f"Bearer {SERVER_KEY}"}
HOME, OTHER = "1168064000", "1168065000"


def ts(day, hh, mm=0):
    return f"2026-12-{day:02d}T{hh:02d}:{mm:02d}:00+09:00"


@pytest.fixture
def town(db):
    db.execute("INSERT INTO regions VALUES (%s, '서울 강남구 역삼1동'), (%s, '서울 강남구 역삼2동')", (HOME, OTHER))
    db.execute("UPDATE users SET region_code = %s WHERE id = 123", (HOME,))
    db.execute("INSERT INTO user_interests (user_id, name, source) VALUES (123, '서예', 'manual'), (123, '등산', 'manual')")
    db.execute("INSERT INTO user_interests (user_id, name, source, removed_at) VALUES (123, '바둑', 'manual', now())")
    # 다른 어르신들 (201~), 555 정지, 556 탈퇴, 666은 u_123이 차단
    db.execute("INSERT INTO users (id, role, name, region_code) OVERRIDING SYSTEM VALUE "
               "SELECT g, 'senior', '이웃' || g, %s FROM generate_series(201, 220) g", (HOME,))
    db.execute("INSERT INTO users (id, role, name, suspended_at, deleted_at) OVERRIDING SYSTEM VALUE VALUES "
               "(555, 'senior', '정지', now(), NULL), (556, 'senior', '탈퇴', NULL, now()), (666, 'senior', '차단', NULL, NULL)")
    db.execute("INSERT INTO user_blocks VALUES (123, 666)")
    return db


def meetup(db, mid, host, hobby, starts, cap=8, members=(), region=HOME, status="open"):
    db.execute("INSERT INTO meetups (id, host_id, hobby, title, description, region_code, place_name, starts_at, "
               "capacity, status) OVERRIDING SYSTEM VALUE VALUES (%s, %s, %s, %s, '연락처 010-0000-0000', %s, "
               "'역삼1동 주민센터 앞', %s, %s, %s)", (mid, host, hobby, f"모임{mid}", region, starts, cap, status))
    for u in (host, *members):
        db.execute("INSERT INTO meetup_members (meetup_id, user_id) VALUES (%s, %s)", (mid, u))


def rec(client, **q):
    return client.get("/meetups/recommendations", params={"user_id": "u_123", **q}, headers=AUTH)


def test_명세5_조건에_맞는_모임만_시작_빠른_순(client, town):
    db = town
    meetup(db, 12, 201, "등산", ts(7, 9), members=(202, 203, 204, 205))
    meetup(db, 15, 206, "서예", ts(10, 14), cap=10, members=(207, 208))
    meetup(db, 20, 212, "서예", ts(9, 14), cap=3, members=(213, 214))        # 자리 없음
    meetup(db, 21, 555, "등산", ts(7, 10))                                    # 정지된 주최자
    meetup(db, 22, 215, "등산", ts(8, 9), members=(666,))                     # 차단한 사람이 참여
    meetup(db, 23, 216, "등산", ts(7, 9), region=OTHER)                       # 다른 동네
    meetup(db, 24, 217, "등산", ts(3, 10, 30))                                # 곧 시작
    meetup(db, 25, 218, "등산", ts(23, 9))                                    # 14일 넘음
    meetup(db, 26, 123, "서예", ts(11, 14))                                   # 내가 연 모임
    meetup(db, 27, 219, "서예", ts(12, 14), members=(123,))                   # 이미 참여
    meetup(db, 28, 220, "등산", ts(9, 9), status="closed")                    # 마감
    meetup(db, 29, 556, "등산", ts(8, 10))                                    # 탈퇴한 주최자
    meetup(db, 30, 209, "바둑", ts(6, 15))                                    # 지운 관심사
    db.execute("INSERT INTO user_blocks VALUES (211, 123)")
    meetup(db, 31, 211, "등산", ts(6, 9))                                     # 주최자가 나를 차단

    res = rec(client, limit="10")
    assert res.status_code == 200
    assert res.json() == {"user_id": "u_123", "empty_reason": None, "meetups": [
        {"meetup_id": "mt_12", "title": "모임12", "hobby": "등산", "place_name": "역삼1동 주민센터 앞",
         "region_name": "서울 강남구 역삼1동", "starts_at": ts(7, 9), "capacity": 8, "joined_count": 5,
         "match_reason": "관심사: 등산"},
        {"meetup_id": "mt_15", "title": "모임15", "hobby": "서예", "place_name": "역삼1동 주민센터 앞",
         "region_name": "서울 강남구 역삼1동", "starts_at": ts(10, 14), "capacity": 10, "joined_count": 3,
         "match_reason": "관심사: 서예"},
    ]}
    assert [m["meetup_id"] for m in rec(client).json()["meetups"]] == ["mt_12", "mt_15"]  # 기본 3개
    assert len(rec(client, limit="1").json()["meetups"]) == 1


def test_명세5_hobby로_찾기와_빈_이유(client, town):
    db = town
    meetup(db, 16, 209, "수중 걷기", ts(8, 10))
    body = rec(client, hobby="수중 걷기").json()
    assert [m["match_reason"] for m in body["meetups"]] == ["대화에서 나온 활동: 수중 걷기"]
    assert rec(client).json()["empty_reason"] == "no_match"
    db.execute("UPDATE user_interests SET removed_at = now()")
    assert rec(client).json() == {"user_id": "u_123", "meetups": [], "empty_reason": "no_interest"}
    db.execute("UPDATE users SET region_code = NULL WHERE id = 123")
    assert rec(client).json()["empty_reason"] == "no_region"


def test_recommend_rejects_nul_in_hobby(client, town):
    res = rec(client, hobby="\0서예")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_REQUEST"


def test_recommend_matches_canonically_equivalent_hobbies(client, town):
    decomposed = unicodedata.normalize("NFD", "서예")
    new = {"user_id": "u_201", "hobby": decomposed, "title": "붓글씨", "place_name": "역삼도서관",
           "starts_at": ts(8, 14), "capacity": 6}
    created = client.post("/senior/meetups", json=new)
    assert created.status_code == 201
    assert town.execute("SELECT hobby FROM meetups").fetchone() == ("서예",)
    meetup(town, 12, 202, decomposed, ts(7, 9))  # 정규화 전에 저장된 모임
    town.execute("UPDATE user_interests SET name = %s WHERE user_id = 123 AND name = '서예'", (decomposed,))
    expected = [("mt_12", "서예"), (created.json()["meetup_id"], "서예")]

    for query in ({}, {"hobby": decomposed}, {"hobby": "서예"}):
        res = rec(client, **query)
        assert res.status_code == 200
        assert [(m["meetup_id"], m["hobby"]) for m in res.json()["meetups"]] == expected


def test_명세5_오류(client, town):
    assert rec(client, limit="0").status_code == 400
    assert rec(client, limit="11").json()["error"]["code"] == "INVALID_REQUEST"
    assert rec(client, user_id="u_999").json()["error"]["code"] == "USER_NOT_FOUND"
    res = client.get("/meetups/recommendations", params={"user_id": "u_123"}, headers={"Authorization": "Bearer x"})
    assert res.status_code == 401


def test_모임_만들기_참여_나가기(client, town, clock):
    new = {"user_id": "u_201", "hobby": "서예", "title": "붓글씨", "place_name": "역삼도서관",
           "starts_at": ts(8, 14), "capacity": 2, "description": "처음 오셔도 돼요"}
    res = client.post("/senior/meetups", json=new)
    assert res.status_code == 201
    mid = res.json()["meetup_id"]
    assert res.json() == {"meetup_id": mid, "joined_count": 1}
    # 앱 목록도 명세 5와 같은 모양
    assert [m["meetup_id"] for m in client.get("/senior/meetups", params={"user_id": "u_123"}).json()["meetups"]] == [mid]

    join = client.post(f"/senior/meetups/{mid}/join", json={"user_id": "u_123"})
    assert join.json() == {"meetup_id": mid, "joined_count": 2}
    assert client.post(f"/senior/meetups/{mid}/join", json={"user_id": "u_123"}).json()["joined_count"] == 2  # 다시 눌러도
    assert client.post(f"/senior/meetups/{mid}/join", json={"user_id": "u_666"}).status_code == 404  # u_123과 차단 관계는 숨김
    assert client.post(f"/senior/meetups/{mid}/join", json={"user_id": "u_202"}).json()["error"]["code"] == "MEETUP_FULL"
    assert client.post(f"/senior/meetups/{mid}/leave", json={"user_id": "u_123"}).json()["joined_count"] == 1
    clock.set(2026, 12, 3, 11)
    assert client.post(f"/senior/meetups/{mid}/join", json={"user_id": "u_123"}).json()["joined_count"] == 2
    assert town.execute("SELECT joined_at, left_at FROM meetup_members WHERE user_id = 123").fetchone() == (
        clock.now, None,
    )
    assert client.post(f"/senior/meetups/{mid}/leave", json={"user_id": "u_201"}).json()["error"]["code"] == \
        "HOST_CANNOT_LEAVE"
    assert client.post("/senior/meetups/mt_999/join", json={"user_id": "u_123"}).status_code == 404


@pytest.mark.parametrize("change", [
    "INSERT INTO user_blocks VALUES (201, 123)",
    "INSERT INTO user_blocks VALUES (123, 203)",
    "UPDATE users SET region_code = NULL WHERE id = 123",
    "UPDATE users SET suspended_at = now() WHERE id = 201",
    "UPDATE users SET deleted_at = now() WHERE id = 201",
])
def test_active_member_can_retry_join_after_eligibility_changes(client, town, clock, change):
    meetup(town, 12, 201, "등산", ts(7, 9), members=(203,))
    url = "/senior/meetups/mt_12"
    body = {"user_id": "u_123"}
    expected = {"meetup_id": "mt_12", "joined_count": 3}
    first = client.post(f"{url}/join", json=body)
    assert first.status_code == 200
    assert first.json() == expected
    joined_at = clock.now
    clock.set(2026, 12, 3, 11)
    town.execute(change)

    retry = client.post(f"{url}/join", json=body)
    assert retry.status_code == 200
    assert retry.json() == expected
    assert town.execute(
        "SELECT joined_at, left_at FROM meetup_members WHERE meetup_id = 12 AND user_id = 123"
    ).fetchone() == (joined_at, None)

    assert client.post(f"{url}/leave", json=body).status_code == 200
    rejoin = client.post(f"{url}/join", json=body)
    assert rejoin.status_code == 404
    assert rejoin.json()["error"]["code"] == "MEETUP_NOT_FOUND"


@pytest.mark.parametrize("blocker, blocked", [(123, 203), (203, 123), (201, 123)])
def test_active_member_can_leave_after_block(client, town, clock, blocker, blocked):
    meetup(town, 12, 201, "등산", ts(7, 9), members=(123, 203))
    town.execute("INSERT INTO user_blocks (blocker_id, blocked_id) VALUES (%s, %s)", (blocker, blocked))

    url = "/senior/meetups/mt_12/leave"
    for user_id in ("u_202", "u_666"):
        nonmember = client.post(url, json={"user_id": user_id})
        assert nonmember.status_code == 404
        assert nonmember.json()["error"]["code"] == "MEETUP_NOT_FOUND"

    host = client.post(url, json={"user_id": "u_201"})
    assert host.status_code == 400
    assert host.json()["error"]["code"] == "HOST_CANNOT_LEAVE"

    left = client.post(url, json={"user_id": "u_123"})
    assert left.status_code == 200
    assert left.json() == {"meetup_id": "mt_12", "joined_count": 2}
    assert town.execute("SELECT left_at FROM meetup_members WHERE meetup_id = 12 AND user_id = 123").fetchone() == (
        clock.now,
    )

    repeat = client.post(url, json={"user_id": "u_123"})
    assert repeat.status_code == 404
    assert repeat.json()["error"]["code"] == "MEETUP_NOT_FOUND"


@pytest.mark.parametrize("over", [{"capacity": 1}, {"capacity": "8"}, {"starts_at": ts(3, 10, 30)},
                                  {"starts_at": ts(17, 10, 1)}, {"starts_at": "2026-12-08T14:00:00"},
                                  {"place_name": " "}, {"hobby": "가" * 21}, {"description": "가" * 501}])
def test_모임_만들기_검사(client, town, over):
    new = {"user_id": "u_201", "hobby": "서예", "title": "붓글씨", "place_name": "역삼도서관",
           "starts_at": ts(8, 14), "capacity": 6, **over}
    assert client.post("/senior/meetups", json=new).json()["error"]["code"] == "INVALID_REQUEST"


def test_동네가_없으면_못_만듦(client, town):
    town.execute("UPDATE users SET region_code = NULL WHERE id = 201")
    new = {"user_id": "u_201", "hobby": "서예", "title": "붓글씨", "place_name": "역삼도서관",
           "starts_at": ts(8, 14), "capacity": 6}
    assert client.post("/senior/meetups", json=new).json()["error"]["code"] == "NO_REGION"


def test_모임_만들기_재시도(client, town, clock):
    new = {"user_id": "u_201", "hobby": "서예", "title": "붓글씨", "place_name": "역삼도서관",
           "starts_at": ts(8, 14), "capacity": 6, "description": "  안내  ",
           "request_id": "069671ee-cedd-4bed-9fd6-dd57fb15d9ff"}
    first = client.post("/senior/meetups", json=new)
    assert first.status_code == 201
    mid = first.json()["meetup_id"]
    assert client.post(f"/senior/meetups/{mid}/join", json={"user_id": "u_123"}).json()["joined_count"] == 2
    clock.set(2026, 12, 9, 10)
    retry = client.post("/senior/meetups", json=new)
    assert retry.status_code == 201
    assert retry.json() == {"meetup_id": mid, "joined_count": 2}  # 처음 1이 아니라 지금 인원
    assert town.execute("SELECT description FROM meetups").fetchall() == [("안내",)]
    assert town.execute("SELECT count(*) FROM meetup_members").fetchone() == (2,)


def mine(client, path="joined", user="u_123"):
    return client.get(f"/senior/meetups/{path}", params={"user_id": user})


def test_참여한_모임은_시작_빠른_순으로(client, town, clock):
    meetup(town, 12, 201, "등산", ts(10, 9), members=(123, 202))
    meetup(town, 13, 123, "서예", ts(5, 14))                                  # 내가 연 모임
    meetup(town, 14, 201, "등산", ts(6, 9))                                   # 참여 안 함
    meetup(town, 15, 201, "등산", ts(6, 9), members=(123,), status="canceled")
    meetup(town, 16, 201, "등산", ts(7, 9), members=(123,))
    assert client.post("/senior/meetups/mt_16/leave", json={"user_id": "u_123"}).status_code == 200
    town.execute("INSERT INTO user_blocks VALUES (201, 123)")                 # 차단돼도 나갈 수 있게 보임
    body = mine(client).json()
    assert [(m["meetup_id"], m["is_host"], m["joined_count"]) for m in body["meetups"]] == [
        ("mt_13", True, 1), ("mt_12", False, 3)]
    assert body["meetups"][0]["starts_at"] == ts(5, 14)
    clock.set(2026, 12, 5, 16, 59)  # 시작하고 3시간까지는 남음
    assert len(mine(client).json()["meetups"]) == 2
    clock.set(2026, 12, 5, 17)
    assert [m["meetup_id"] for m in mine(client).json()["meetups"]] == ["mt_12"]


def test_모임_상세(client, town, clock):
    meetup(town, 12, 201, "바둑", ts(7, 9), members=(202,))                   # 관심사가 아니어도 열림
    assert mine(client, "mt_12").json() == {
        "meetup_id": "mt_12", "title": "모임12", "hobby": "바둑", "place_name": "역삼1동 주민센터 앞",
        "region_name": "서울 강남구 역삼1동", "starts_at": ts(7, 9), "capacity": 8, "joined_count": 2,
        "is_member": False, "is_host": False, "host_active": True, "is_open": True}
    assert client.post("/senior/meetups/mt_12/join", json={"user_id": "u_123"}).status_code == 200
    assert mine(client, "mt_12").json()["is_member"] is True
    assert mine(client, "mt_12", "u_201").json()["is_host"] is True
    clock.set(2026, 12, 7, 9)
    assert mine(client, "mt_12").json()["is_open"] is False


def test_모임_상세_숨김은_참여와_같은_조건(client, town):
    meetup(town, 21, 555, "등산", ts(7, 10))                                  # 정지된 주최자
    meetup(town, 22, 215, "등산", ts(8, 9), members=(666,))                   # 차단한 사람이 참여
    meetup(town, 23, 216, "등산", ts(7, 9), region=OTHER)
    meetup(town, 24, 217, "등산", ts(7, 9), status="canceled")
    for mid in ("mt_21", "mt_22", "mt_23", "mt_24", "mt_999", "x"):
        res = mine(client, mid)
        assert (res.status_code, res.json()["error"]["code"]) == (404, "MEETUP_NOT_FOUND"), mid
    # 이미 참여 중이면 차단돼도 열어서 나갈 수 있음
    town.execute("INSERT INTO meetup_members (meetup_id, user_id) VALUES (22, 123)")
    assert mine(client, "mt_22").json()["is_member"] is True


@pytest.mark.parametrize("path", ["joined", "mt_12"])
def test_참여한_모임과_상세는_어르신만(client, town, path):
    assert mine(client, path, "u_789").json()["error"]["code"] == "NOT_SENIOR"


@pytest.mark.parametrize("column", ["suspended_at", "deleted_at"])
def test_주최자가_정지_탈퇴하면_참여자에게_알림(client, town, column):
    meetup(town, 12, 201, "등산", ts(7, 9), members=(123,))
    assert mine(client).json()["meetups"][0]["host_active"] is True
    town.execute(f"UPDATE users SET {column} = now() WHERE id = 201")
    assert mine(client).json()["meetups"][0]["host_active"] is False
    body = mine(client, "mt_12").json()
    assert (body["is_member"], body["host_active"], body["is_open"]) == (True, False, False)
    assert client.post("/senior/meetups/mt_12/leave", json={"user_id": "u_123"}).status_code == 200
