"""사용자 읽기. 할 일 날짜·시각은 그 사용자의 시간대(users.timezone)로 셈합니다."""

from dataclasses import dataclass, field
from datetime import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ApiError, invalid, user_not_found
from .ids import from_ref, to_ref

# user_preferences 행이 없을 때 (schema.sql 기본값과 같음)
DEFAULT_HINT_TIMES = {"morning": time(8), "noon": time(12), "evening": time(18), "bedtime": time(21)}
DEFAULT_QUIET = (time(22), time(7))


@dataclass(frozen=True)
class User:
    id: int
    role: str
    tz: ZoneInfo
    hint_times: dict[str, time] = field(default_factory=lambda: dict(DEFAULT_HINT_TIMES))
    # 방해 금지 시간 (받는 사람 자신의 값, DB README 13). 둘 다 None이면 없음. 자정을 넘을 수 있음 (22:00~07:00)
    quiet_start: time | None = DEFAULT_QUIET[0]
    quiet_end: time | None = DEFAULT_QUIET[1]

    def is_quiet(self, at: time) -> bool:
        if self.quiet_start is None or self.quiet_end is None:
            return False
        if self.quiet_start <= self.quiet_end:
            return self.quiet_start <= at < self.quiet_end
        return at >= self.quiet_start or at < self.quiet_end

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
               p.morning_time, p.noon_time, p.evening_time, p.bedtime_time,
               p.user_id IS NOT NULL AS has_prefs, p.quiet_start, p.quiet_end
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
    quiet = (row["quiet_start"], row["quiet_end"]) if row["has_prefs"] else DEFAULT_QUIET
    return User(id=row["id"], role=row["role"], tz=tz, hint_times=hints, quiet_start=quiet[0], quiet_end=quiet[1])


def require_senior(user: User, message: str = "어르신 계정만 할 일을 쓸 수 있습니다") -> User:
    """어르신 계정만 쓰는 API (할 일, 보호자 번호). 보호자는 어르신의 할 일을 추가·고치기·끝내기 할 수 없음
    (senior-todos.md, MVP). 기본 문구는 할 일 API용이라, 다른 API는 message를 넘김."""
    if user.role != "senior":
        raise ApiError(403, "NOT_SENIOR", message)
    return user
