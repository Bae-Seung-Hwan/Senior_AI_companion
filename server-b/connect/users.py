"""사용자 읽기. 할 일 날짜·시각은 그 사용자의 시간대(users.timezone)로 셈합니다."""

from dataclasses import dataclass, field
from datetime import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import invalid, user_not_found
from .ids import from_ref, to_ref

# user_preferences 행이 없을 때 (schema.sql 기본값과 같음)
DEFAULT_HINT_TIMES = {"morning": time(8), "noon": time(12), "evening": time(18), "bedtime": time(21)}


@dataclass(frozen=True)
class User:
    id: int
    role: str
    tz: ZoneInfo
    hint_times: dict[str, time] = field(default_factory=lambda: dict(DEFAULT_HINT_TIMES))

    @property
    def ref(self) -> str:
        return to_ref("u", self.id)


def load_user(conn, ref: object) -> User:
    """명세 공통: 비었으면 400, 없는 사용자(탈퇴 포함)면 404 USER_NOT_FOUND."""
    if not isinstance(ref, str) or not ref.strip():
        raise invalid("user_id가 필요합니다")
    uid = from_ref("u", ref)
    if uid is None:
        raise user_not_found()
    row = conn.execute(
        """
        SELECT u.id, u.role, u.timezone,
               p.morning_time, p.noon_time, p.evening_time, p.bedtime_time
          FROM users u
          LEFT JOIN user_preferences p ON p.user_id = u.id
         WHERE u.id = %s AND u.deleted_at IS NULL
        """,
        (uid,),
    ).fetchone()
    if row is None:
        raise user_not_found()
    try:
        tz = ZoneInfo(row["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("Asia/Seoul")
    hints = dict(DEFAULT_HINT_TIMES)
    for name in hints:
        if row[f"{name}_time"] is not None:
            hints[name] = row[f"{name}_time"]
    return User(id=row["id"], role=row["role"], tz=tz, hint_times=hints)
