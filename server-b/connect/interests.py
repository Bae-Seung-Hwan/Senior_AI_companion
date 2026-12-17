"""취미·관심사 (명세 2, #53).

- POST /interests (A → B): 대화에서 나온 관심사를 저장. 항목마다 added / already_exists / recently_removed
- GET /senior/interests, DELETE /senior/interests (앱): 본인이 보고 지움

original_text는 민감정보라 로그에 남기지 않고, 본인 목록에서만 돌려줌 (보호자에게는 안 보임).
"""

import unicodedata
import uuid
from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from .errors import ApiError, bad, invalid
from .users import User

MAX_PER_REQUEST = 5
MAX_NAME_LENGTH = 20
MAX_ORIGINAL_TEXT_LENGTH = 500
MAX_SOURCE_ID_LENGTH = 128
RECENTLY_REMOVED = timedelta(days=90)  # 임시 (명세 2 회의 #68)


def _iso(at: datetime, user: User) -> str:
    return at.astimezone(user.tz).replace(microsecond=0).isoformat()


def _text(value, field: str, max_length: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise invalid(f"{field}가 필요합니다")
    if len(value) > max_length or "\0" in value:
        raise invalid(f"{field}는 {max_length}자 이하의 텍스트여야 합니다")
    return value


def _name(value: object) -> str:
    return unicodedata.normalize("NFC", value.strip()) if isinstance(value, str) else ""


def _validate(body: dict) -> list[dict]:
    items = body.get("interests")
    if not isinstance(items, list):
        raise invalid("interests가 필요합니다")
    if not 1 <= len(items) <= MAX_PER_REQUEST:
        raise bad("TOO_MANY_INTERESTS", f"interests는 1~{MAX_PER_REQUEST}개여야 합니다")
    out = []
    for item in items:
        if not isinstance(item, dict):
            raise invalid("interests의 각 항목은 객체여야 합니다")
        name = _name(item.get("name"))
        if not 1 <= len(name) <= MAX_NAME_LENGTH or "\0" in name:
            raise bad("INVALID_INTEREST_NAME", f"name은 1~{MAX_NAME_LENGTH}자여야 합니다")
        source = item.get("source")
        if not isinstance(source, dict):
            raise invalid("source가 필요합니다")
        out.append({
            "name": name,
            "original_text": _text(item.get("original_text"), "original_text", MAX_ORIGINAL_TEXT_LENGTH),
            "conversation_id": _text(source.get("conversation_id"), "source.conversation_id", MAX_SOURCE_ID_LENGTH),
            "message_id": _text(source.get("message_id"), "source.message_id", MAX_SOURCE_ID_LENGTH),
        })
    return out


def current(conn, user: User, *, with_text: bool = False) -> list[dict]:
    rows = conn.execute(
        "SELECT name, source, original_text, created_at FROM user_interests"
        " WHERE user_id = %s AND removed_at IS NULL ORDER BY created_at, id",
        (user.id,),
    ).fetchall()
    out = []
    for r in rows:
        item = {"name": r["name"], "source": r["source"], "added_at": _iso(r["created_at"], user)}
        if with_text:
            item["original_text"] = r["original_text"]
        out.append(item)
    return out


class _SameRequest(Exception):
    pass


def _lock_writes(conn, user: User) -> None:
    # Serialize additions and removals for this senior until the transaction ends.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('interests_write', %s))", (user.id,))


def _seen(conn, rid: str, user: User) -> tuple[int, dict] | None:
    row = conn.execute(
        "SELECT user_id, results, interests_snapshot FROM interest_requests WHERE request_id = %s", (rid,),
    ).fetchone()
    if row is None:
        return None
    if row["user_id"] != user.id:
        raise invalid("request_id가 이미 다른 사용자의 요청에 쓰였습니다")
    snapshot = row["interests_snapshot"]
    if snapshot is None:  # 기존 요청은 목록 스냅샷이 없으므로 이전 응답 방식을 유지
        snapshot = current(conn, user)
    return 200, {"user_id": user.ref, "results": row["results"], "interests": snapshot}


def add(conn, user: User, body: dict, now: datetime) -> tuple[int, dict]:
    """POST /interests. 같은 request_id면 처음 응답을 그대로 돌려줌."""
    try:
        rid = str(uuid.UUID(str(body.get("request_id"))))
    except ValueError:
        raise invalid("request_id는 UUID여야 합니다") from None
    try:
        with conn.transaction():  # request_id가 동시에 겹치면 이 요청이 넣은 관심사까지 되돌림
            _lock_writes(conn, user)
            if (seen := _seen(conn, rid, user)) is not None:
                return seen
            items = _validate(body)
            results = [{"name": i["name"], "status": _add_one(conn, user, i, rid, now)} for i in items]
            snapshot = current(conn, user)
            if conn.execute(
                "INSERT INTO interest_requests (request_id, user_id, results, interests_snapshot)"
                " VALUES (%s, %s, %s, %s)"
                " ON CONFLICT DO NOTHING RETURNING request_id",
                (rid, user.id, Jsonb(results), Jsonb(snapshot)),
            ).fetchone() is None:
                raise _SameRequest
            return 200, {"user_id": user.ref, "results": results, "interests": snapshot}
    except _SameRequest:
        return _seen(conn, rid, user)


def _add_one(conn, user: User, item: dict, rid: str, now: datetime) -> str:
    # Compare legacy names in NFC as well so existing rows still prevent duplicates and re-additions.
    state = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM user_interests WHERE user_id = %s AND normalize(name) = %s"
        " AND removed_at IS NULL) AS active,"
        " EXISTS (SELECT 1 FROM user_interests WHERE user_id = %s AND normalize(name) = %s"
        " AND removed_at > %s) AS removed",
        (user.id, item["name"], user.id, item["name"], now - RECENTLY_REMOVED),
    ).fetchone()
    if state["active"]:
        return "already_exists"
    if state["removed"]:
        return "recently_removed"
    # 같은 이름이 이미 있으면(동시 요청 포함) 부분 유니크 인덱스에 걸려 아무것도 안 넣음
    inserted = conn.execute(
        """
        INSERT INTO user_interests (user_id, name, source, original_text, conversation_id, message_id, request_id,
                                    created_at)
        VALUES (%s, %s, 'voice', %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, name) WHERE removed_at IS NULL DO NOTHING RETURNING id
        """,
        (user.id, item["name"], item["original_text"], item["conversation_id"], item["message_id"], rid, now),
    ).fetchone()
    return "added" if inserted else "already_exists"


def remove(conn, user: User, name: str | None, now: datetime) -> dict:
    """DELETE /senior/interests?name=…: 본인이 지움. 지운 줄은 남겨서 90일 동안 대화로 다시 넣지 않음."""
    name = _name(name)
    if not name or "\0" in name:
        raise invalid("name이 필요합니다")
    with conn.transaction():
        _lock_writes(conn, user)
        row = conn.execute(
            "UPDATE user_interests SET removed_at = %s"
            " WHERE user_id = %s AND normalize(name) = %s AND removed_at IS NULL"
            " RETURNING id",
            (now, user.id, name),
        ).fetchone()
        if row is None:
            raise ApiError(404, "NOT_FOUND", "지금 관심사에 없는 이름입니다")
        return {"user_id": user.ref, "interests": current(conn, user, with_text=True)}
