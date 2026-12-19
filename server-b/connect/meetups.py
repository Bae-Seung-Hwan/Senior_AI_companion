"""모임 (#54) + 모임 목록 조회 (명세 5, #57).

- recommend: 명세 5 GET /meetups/recommendations (A → B). 앱의 "내 동네 모임" 목록도 같은 걸 씀
- create / join / leave: 앱에서 모임 만들기·참여·나가기 (#54)
- joined / detail: 앱의 "참여한 모임"과 모임 상세 (#55)

응답 모양과 고르는 조건은 mock tools/mocks/meetup_mock.py와 같음. 위치는 행정동 코드(regions)만 맞춤.
shortcut: 같은 행정동만 매칭, 이웃 동·거리 계산은 명세 5 회의(#68) 뒤에.
"""

import unicodedata
from datetime import datetime, timedelta

from .errors import ApiError, bad, invalid
from .ids import from_ref, to_ref
from .todos import require_uuid
from .users import User

DEFAULT_LIMIT, MAX_LIMIT = 3, 10
MAX_HOBBY = 20
MAX_DESCRIPTION = 500
WINDOW_START = timedelta(hours=1)   # 임시 (명세 5): 1시간 뒤 ~ 14일 안
WINDOW_END = timedelta(days=14)
JOINED_KEEP = timedelta(hours=3)    # 임시: 시작하고 이만큼은 "참여한 모임"에 남김 (가는 길에 장소를 다시 보게)

# 차단 관계(#56): 어느 쪽이 막았든
_BLOCKED = """EXISTS (SELECT 1 FROM user_blocks b
                       WHERE (b.blocker_id = %(me)s AND b.blocked_id = {who})
                          OR (b.blocked_id = %(me)s AND b.blocker_id = {who}))"""


def _region(conn, user: User) -> str | None:
    return conn.execute("SELECT region_code FROM users WHERE id = %s", (user.id,)).fetchone()["region_code"]


def _limit(raw: str | None) -> int:
    if raw is None:
        return DEFAULT_LIMIT
    digits = raw.lstrip("0")
    if not digits.isascii() or not digits.isdigit() or len(digits) > len(str(MAX_LIMIT)):
        raise invalid(f"limit은 1~{MAX_LIMIT}이어야 합니다")
    limit = int(digits)
    if limit > MAX_LIMIT:
        raise invalid(f"limit은 1~{MAX_LIMIT}이어야 합니다")
    return limit


def _text(value, name: str, max_len: int) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(text) <= max_len:
        raise invalid(f"{name}은 1~{max_len}자여야 합니다")
    return text


def _hobby(value: object) -> str:
    if isinstance(value, str):
        value = unicodedata.normalize("NFC", value)
    return _text(value, "hobby", MAX_HOBBY)


def _card(r: dict, user: User) -> dict:
    """명세 5 모임 한 칸. 주최자·참여자·모임 설명은 내보내지 않음."""
    return {
        "meetup_id": to_ref("mt", r["id"]), "title": r["title"], "hobby": r["hobby"],
        "place_name": r["place_name"], "region_name": r["region_name"],
        "starts_at": r["starts_at"].astimezone(user.tz).isoformat(), "capacity": r["capacity"],
        "joined_count": r["joined"],
    }


def recommend(conn, user: User, now: datetime, limit: str | None = None, hobby: str | None = None) -> dict:
    n = _limit(limit)
    if hobby is not None:
        if "\0" in hobby:
            raise invalid("hobby에 NUL 문자를 넣을 수 없습니다")
        hobby = _hobby(hobby)

    def empty(reason):
        return {"user_id": user.ref, "meetups": [], "empty_reason": reason}

    # 빈 결과의 이유는 no_region → no_interest → no_match 순서로 먼저 맞는 것 하나 (명세 5)
    region = _region(conn, user)
    if region is None:
        return empty("no_region")
    if hobby:
        wanted = [hobby]
    else:
        wanted = [r["name"] for r in conn.execute(
            "SELECT normalize(name) AS name FROM user_interests WHERE user_id = %s AND removed_at IS NULL",
            (user.id,))]
        if not wanted:
            return empty("no_interest")

    # 기존 모임에도 정규화되지 않은 취미가 있을 수 있다.
    rows = conn.execute(
        f"""
        SELECT m.id, m.title, normalize(m.hobby) AS hobby, m.place_name, r.name AS region_name, m.starts_at, m.capacity,
               (SELECT count(*) FROM meetup_members x WHERE x.meetup_id = m.id AND x.left_at IS NULL) AS joined
          FROM meetups m
          JOIN regions r ON r.code = m.region_code
          JOIN users h ON h.id = m.host_id
         WHERE m.region_code = %(region)s AND normalize(m.hobby) = ANY(%(wanted)s) AND m.status = 'open'
           AND m.starts_at BETWEEN %(from)s AND %(to)s
           AND m.host_id <> %(me)s
           AND h.suspended_at IS NULL AND h.deleted_at IS NULL
           AND NOT {_BLOCKED.format(who="m.host_id")}
           AND NOT EXISTS (SELECT 1 FROM meetup_members x WHERE x.meetup_id = m.id AND x.left_at IS NULL
                              AND (x.user_id = %(me)s OR {_BLOCKED.format(who="x.user_id")}))
           AND (SELECT count(*) FROM meetup_members x WHERE x.meetup_id = m.id AND x.left_at IS NULL) < m.capacity
         ORDER BY m.starts_at, m.id
         LIMIT %(n)s
        """,
        {"region": region, "wanted": wanted, "from": now + WINDOW_START, "to": now + WINDOW_END,
         "me": user.id, "n": n},
    ).fetchall()
    if not rows:
        return empty("no_match")
    return {
        "user_id": user.ref,
        "meetups": [{
            **_card(r, user),
            "match_reason": f"대화에서 나온 활동: {hobby}" if hobby else f"관심사: {r['hobby']}",
        } for r in rows],
        "empty_reason": None,
    }


_MINE = """SELECT m.id, m.title, normalize(m.hobby) AS hobby, m.place_name, r.name AS region_name, m.starts_at,
                  m.capacity, m.status, m.host_id, m.region_code, h.suspended_at, h.deleted_at,
                  (SELECT count(*) FROM meetup_members x WHERE x.meetup_id = m.id AND x.left_at IS NULL) AS joined,
                  EXISTS (SELECT 1 FROM meetup_members x WHERE x.meetup_id = m.id AND x.left_at IS NULL
                             AND x.user_id = %(me)s) AS is_member
             FROM meetups m JOIN regions r ON r.code = m.region_code JOIN users h ON h.id = m.host_id"""


def _host_active(m: dict) -> bool:
    """정지·탈퇴한 주최자가 아닌지. 이미 참여한 분께 모르고 가시지 않게 알린다."""
    return m["suspended_at"] is None and m["deleted_at"] is None


def joined(conn, user: User, now: datetime) -> dict:
    """참여 중인 모임(내가 연 것 포함), 시작 빠른 순. 추천 목록에는 안 나와서 여기서 보고 취소한다.

    차단·동네 변경이 있어도 보여 준다. 나가기는 할 수 있어야 하므로.
    """
    rows = conn.execute(
        f"""SELECT * FROM ({_MINE} WHERE m.status <> 'canceled' AND m.starts_at > %(from)s) t
             WHERE is_member ORDER BY starts_at, id""", {"me": user.id, "from": now - JOINED_KEEP}).fetchall()
    return {"user_id": user.ref, "meetups": [{**_card(r, user), "is_host": r["host_id"] == user.id,
                                              "host_active": _host_active(r)} for r in rows]}


def detail(conn, user: User, meetup_id: str, now: datetime) -> dict:
    """모임 하나. 참여 중이 아니면 새로 참여할 때와 같은 조건으로 숨긴다 (차단·다른 동네·정지된 주최자)."""
    mid = from_ref("mt", meetup_id)
    m = mid and conn.execute(f"{_MINE} WHERE m.id = %(mid)s", {"me": user.id, "mid": mid}).fetchone()
    if not m or m["status"] == "canceled":
        raise ApiError(404, "MEETUP_NOT_FOUND", "모임을 찾을 수 없습니다")
    if not m["is_member"]:
        if not _host_active(m) or m["region_code"] != _region(conn, user):
            raise ApiError(404, "MEETUP_NOT_FOUND", "모임을 찾을 수 없습니다")
        _check_blocks(conn, user, m)
    return {**_card(m, user), "is_member": m["is_member"], "is_host": m["host_id"] == user.id,
            "host_active": _host_active(m),
            "is_open": m["status"] == "open" and m["starts_at"] > now and _host_active(m)}


def _starts_at(value, now: datetime) -> datetime:
    try:
        at = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        at = None
    if at is None or at.tzinfo is None:
        raise invalid("starts_at은 시간대가 있는 ISO 8601 시각이어야 합니다")
    if not now + WINDOW_START <= at <= now + WINDOW_END:
        raise invalid(f"starts_at은 1시간 뒤 ~ {WINDOW_END.days}일 안이어야 합니다")
    return at


def _active_region(conn, user: User) -> str | None:
    # 정지 처리와 같은 주최자의 생성 재시도를 사용자 행에서 직렬화한다.
    row = conn.execute(
        "SELECT region_code, suspended_at, deleted_at FROM users WHERE id = %s FOR NO KEY UPDATE",
        (user.id,),
    ).fetchone()
    if row is None or row["suspended_at"] is not None or row["deleted_at"] is not None:
        raise ApiError(403, "FORBIDDEN", "모임을 만들거나 참여할 수 없는 계정입니다")
    return row["region_code"]


def create(conn, user: User, body: dict, now: datetime) -> dict:
    region = _active_region(conn, user)
    request_id = body.get("request_id")
    if request_id is not None:
        request_id = require_uuid(request_id)
        existing = conn.execute(
            "SELECT id FROM meetups WHERE host_id = %s AND request_id = %s", (user.id, request_id),
        ).fetchone()
        if existing:
            return {"meetup_id": to_ref("mt", existing["id"]), "joined_count": _joined(conn, existing["id"])}
    if region is None:
        raise bad("NO_REGION", "동네를 먼저 정해 주세요")
    hobby = _hobby(body.get("hobby"))
    title = _text(body.get("title"), "title", 40)
    # 첫 만남 안전: 공공장소 이름만 받음 (주민센터·도서관 등). 주소·좌표는 받지 않음
    place = _text(body.get("place_name"), "place_name", 40)
    starts_at = _starts_at(body.get("starts_at"), now)
    cap = body.get("capacity")
    if type(cap) is not int or not 2 <= cap <= 50:
        raise invalid("capacity는 2~50이어야 합니다 (주최자 포함)")
    desc = body.get("description")
    if desc is not None and not isinstance(desc, str):
        raise invalid("description은 글자여야 합니다")
    if desc is not None:
        desc = desc.strip() or None
    if desc is not None and len(desc) > MAX_DESCRIPTION:
        raise invalid(f"description은 {MAX_DESCRIPTION}자 이하여야 합니다")
    mid = conn.execute(
        """INSERT INTO meetups (host_id, hobby, title, description, region_code, place_name, starts_at, capacity,
                                request_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (user.id, hobby, title, desc, region, place, starts_at, cap, request_id),
    ).fetchone()["id"]
    conn.execute("INSERT INTO meetup_members (meetup_id, user_id, joined_at) VALUES (%s, %s, %s)", (mid, user.id, now))
    return {"meetup_id": to_ref("mt", mid), "joined_count": 1}


def _load(conn, meetup_id: str) -> dict:
    mid = from_ref("mt", meetup_id)
    row = mid and conn.execute(
        """SELECT m.id, m.host_id, m.status, m.starts_at, m.capacity, m.region_code,
                  h.suspended_at, h.deleted_at
             FROM meetups m JOIN users h ON h.id = m.host_id
            WHERE m.id = %s FOR NO KEY UPDATE OF m""", (mid,)).fetchone()
    if not row:
        raise ApiError(404, "MEETUP_NOT_FOUND", "모임을 찾을 수 없습니다")
    return row


def _joined(conn, mid: int) -> int:
    return conn.execute("SELECT count(*) AS n FROM meetup_members WHERE meetup_id = %s AND left_at IS NULL",
                        (mid,)).fetchone()["n"]


def _check_blocks(conn, user: User, m: dict) -> None:
    blocked = conn.execute(
        f"""SELECT {_BLOCKED.format(who="%(host)s")} OR EXISTS (
                SELECT 1 FROM meetup_members x WHERE x.meetup_id = %(mid)s AND x.left_at IS NULL
                  AND {_BLOCKED.format(who="x.user_id")}
            ) AS blocked""", {"mid": m["id"], "host": m["host_id"], "me": user.id}).fetchone()
    if blocked["blocked"]:
        raise ApiError(404, "MEETUP_NOT_FOUND", "모임을 찾을 수 없습니다")


def join(conn, user: User, meetup_id: str, now: datetime) -> dict:
    region = _active_region(conn, user)
    m = _load(conn, meetup_id)
    already = conn.execute("SELECT left_at FROM meetup_members WHERE meetup_id = %s AND user_id = %s",
                           (m["id"], user.id)).fetchone()
    if already and already["left_at"] is None:
        return {"meetup_id": meetup_id, "joined_count": _joined(conn, m["id"])}
    if m["suspended_at"] is not None or m["deleted_at"] is not None or m["region_code"] != region:
        raise ApiError(404, "MEETUP_NOT_FOUND", "모임을 찾을 수 없습니다")
    _check_blocks(conn, user, m)
    if m["status"] != "open" or m["starts_at"] <= now:
        raise ApiError(409, "MEETUP_CLOSED", "모집이 끝난 모임입니다")
    if _joined(conn, m["id"]) >= m["capacity"]:
        raise ApiError(409, "MEETUP_FULL", "자리가 다 찼습니다")
    conn.execute(
        """INSERT INTO meetup_members (meetup_id, user_id, joined_at) VALUES (%s, %s, %s)
           ON CONFLICT (meetup_id, user_id) DO UPDATE SET left_at = NULL, joined_at = EXCLUDED.joined_at""",
        (m["id"], user.id, now))
    return {"meetup_id": meetup_id, "joined_count": _joined(conn, m["id"])}


def leave(conn, user: User, meetup_id: str, now: datetime) -> dict:
    m = _load(conn, meetup_id)
    if m["host_id"] == user.id:
        raise bad("HOST_CANNOT_LEAVE", "주최자는 나갈 수 없습니다")
    updated = conn.execute(
        """UPDATE meetup_members SET left_at = %s
            WHERE meetup_id = %s AND user_id = %s AND left_at IS NULL RETURNING user_id""",
        (now, m["id"], user.id),
    ).fetchone()
    if updated is None:
        raise ApiError(404, "MEETUP_NOT_FOUND", "모임을 찾을 수 없습니다")
    return {"meetup_id": meetup_id, "joined_count": _joined(conn, m["id"])}
