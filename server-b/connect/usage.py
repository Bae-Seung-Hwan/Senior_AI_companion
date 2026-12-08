"""대화 사용량 (명세 6). 무료 등급의 하루 대화 횟수를 센다.

- 6-1 GET /usage/{user_id}/today: 지금 새 대화를 시작해도 되는지 (`allowed`)
- 6-2 POST /usage/conversations: 대화 1회 기록. 대화 하나에 usage_conversations 한 줄 (request_id PK)

규칙 (mock tools/mocks/user_mock.py와 같음):
- 한도는 등급(명세 7 plan)으로 정함: free 10회(임시, #67 회의), basic·premium 무제한(null)
- 날짜는 **사용자 시간대 자정** 경계. 6-2는 A가 보낸 started_at의 날짜로 셈 (B 장애 뒤 늦게 기록해도 대화한 날짜로)
- 한도를 넘어도 기록을 거절하지 않음: 201 + allowed: false (used가 limit보다 클 수 있음)
- 같은 request_id면 횟수를 늘리지 않고 200 + 그 날짜의 **지금** 횟수 (#99 긴급 알림과 같은 원칙).
  다른 사용자로 같은 request_id를 보내면 400
"""

import uuid
from datetime import date, datetime, time, timedelta

from .errors import invalid
from .profile import current_plan
from .users import User, load_user

FREE_DAILY_LIMIT = 10  # 임시값 (명세 6 "회의에서 정할 것")


def limit_for(plan: str) -> int | None:
    return FREE_DAILY_LIMIT if plan == "free" else None


def _summary(conn, user: User, day) -> dict:
    used = conn.execute(
        "SELECT count(*) AS n FROM usage_conversations WHERE user_id = %s AND date = %s", (user.id, day)
    ).fetchone()["n"]
    limit = limit_for(current_plan(conn, user.id))
    resets_at = datetime.combine(day + timedelta(days=1), time(0), tzinfo=user.tz)
    return {
        "user_id": user.ref,
        "date": day.isoformat(),
        "limit": limit,
        "used": used,
        "remaining": None if limit is None else max(limit - used, 0),
        "allowed": limit is None or used < limit,
        "resets_at": resets_at.isoformat(),
    }


def today(conn, user: User, now: datetime) -> dict:
    return _summary(conn, user, now.astimezone(user.tz).date())


def _request_id(value) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise invalid("request_id는 UUID여야 합니다") from None


def _started_at(value) -> datetime:
    if not isinstance(value, str):
        raise invalid("started_at이 필요합니다 (시간대가 있는 ISO 8601)")
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        raise invalid("started_at은 ISO 8601 시각이어야 합니다") from None
    if at.tzinfo is None:
        raise invalid("started_at에 시간대가 필요합니다")
    return at


def _local_day(at: datetime, user: User) -> date:
    """사용자 시간대 날짜. 날짜 범위 끝이라 바꿀 수 없거나 다음 자정(resets_at)을 못 만들면 400.

    500이면 A가 B 장애로 보고 같은 기록을 계속 다시 보낸다 (명세 6 "B 장애 시").
    """
    try:
        day = at.astimezone(user.tz).date()
    except OverflowError:
        day = None
    if day is None or day == date.max:
        raise invalid("started_at이 날짜 범위를 벗어났습니다")
    return day


def _existing(conn, rid: str, user_ref) -> tuple[int, dict]:
    row = conn.execute("SELECT user_id, date FROM usage_conversations WHERE request_id = %s", (rid,)).fetchone()
    user = load_user(conn, user_ref)
    if row["user_id"] != user.id:
        raise invalid("다른 사용자의 기록에 쓴 request_id입니다")
    return 200, _summary(conn, user, row["date"])


def record(conn, body: dict) -> tuple[int, dict]:
    rid = _request_id(body.get("request_id"))
    if conn.execute("SELECT 1 FROM usage_conversations WHERE request_id = %s", (rid,)).fetchone():
        return _existing(conn, rid, body.get("user_id"))
    user = load_user(conn, body.get("user_id"))
    conv = body.get("conversation_id")
    if not isinstance(conv, str) or not conv.strip():
        raise invalid("conversation_id가 필요합니다")
    started_at = _started_at(body.get("started_at"))
    day = _local_day(started_at, user)
    inserted = conn.execute(
        """
        INSERT INTO usage_conversations (request_id, user_id, conversation_id, started_at, date)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (request_id) DO NOTHING
        RETURNING request_id
        """,
        (rid, user.id, conv.strip(), started_at, day),
    ).fetchone()
    if inserted is None:  # 같은 request_id가 동시에 들어옴
        return _existing(conn, rid, body.get("user_id"))
    return 201, _summary(conn, user, day)
