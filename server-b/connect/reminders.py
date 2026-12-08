"""할 일 알림 줄 (#47): 예약(`reminders`)과 어르신 앱의 알림 버튼 (T6).

규칙 (docs/screens/senior-todos.md T6, docs/db/README.md 14):
- 시각이 있는 할 일의 회차마다 정한 시각(`due`) 줄 하나. 오늘·내일 회차까지 미리 만들고, 보내는 스레드가 날마다 채움
- 정각 알림을 보내면 10분 뒤 다시 알림(`repeat`) 줄 하나 (notifier). 대답(끝냄, 일정의 "알겠어요")하면 취소
- "10분 뒤에 다시 알려 줘요"는 새 줄 없이 그 회차의 `repeat` 줄을 누른 때부터 10분 뒤로 옮김. 이미 보냈으면 409.
  옮긴 시각이 방해 금지 시간이면 409 `QUIET_HOURS` (보내는 스레드가 방해 금지 시간의 다시 알림을 버려서, 받아 주면
  "다시 알려 드릴게요"라고 해 놓고 안 울림). 원래 다시 알림 줄은 그대로 둠
- 미리 알림(`before`)은 아직 만들지 않음 (#77 정할 것 5가 정해지면)
"""

from datetime import date, datetime, timedelta

from psycopg import errors as pg_errors

from .errors import ApiError, invalid
from .ids import from_ref, to_ref
from .occurrences import clock_of, occurs_on
from .users import User

HORIZON_DAYS = 2  # 오늘·내일 회차까지 줄을 미리 만듦
REPEAT_AFTER = timedelta(minutes=10)


def iso(at: datetime | None, user: User) -> str | None:
    return at.astimezone(user.tz).replace(microsecond=0).isoformat() if at else None


def cancel_unsent(conn, todo_id: int, occurrence_date: date | None = None, kind: str | None = None) -> int:
    """아직 안 보낸 줄(scheduled)을 취소. 회차·종류로 좁힐 수 있음. 보낸 줄은 그대로."""
    sql = "UPDATE reminders SET status = 'canceled' WHERE todo_id = %s AND status = 'scheduled'"
    args: list = [todo_id]
    if occurrence_date is not None:
        sql += " AND occurrence_date = %s"
        args.append(occurrence_date)
    if kind is not None:
        sql += " AND kind = %s"
        args.append(kind)
    return conn.execute(sql, args).rowcount


def plan(conn, todo: dict, user: User, now: datetime) -> int:
    """앞으로의 회차(오늘·내일)에 정한 시각 줄을 만듦. 만든 줄 수.

    건너뛰는 회차: 시각 미정, 이미 지난 시각, 끝낸 회차, 그 회차에 취소되지 않은 due 줄이 이미 있음
    (보냈거나 예약됨. 시각을 고친 날 이미 울렸으면 그날은 다시 울리지 않음). 여러 번 불러도 같음.
    """
    clock = clock_of(todo, user)
    if clock is None:
        return 0
    today = now.astimezone(user.tz).date()
    made = 0
    for offset in range(HORIZON_DAYS):
        d = today + timedelta(days=offset)
        at = datetime.combine(d, clock, user.tz)
        if not occurs_on(todo, d) or at < now:
            continue
        made += conn.execute(
            """
            INSERT INTO reminders (todo_id, occurrence_date, scheduled_at, kind)
            SELECT %(todo)s, %(d)s, %(at)s, 'due'
             WHERE NOT EXISTS (SELECT 1 FROM todo_completions WHERE todo_id = %(todo)s AND occurrence_date = %(d)s)
               AND NOT EXISTS (SELECT 1 FROM reminders WHERE todo_id = %(todo)s AND occurrence_date = %(d)s
                                AND kind = 'due' AND status <> 'canceled')
            ON CONFLICT DO NOTHING
            """,
            {"todo": todo["id"], "d": d, "at": at},
        ).rowcount
    return made


def add_repeat(conn, todo_id: int, occurrence_date: date, at: datetime) -> bool:
    """회차마다 다시 알림 하나 (reminders_one_repeat). 재시도해도 한 줄."""
    return conn.execute(
        """
        INSERT INTO reminders (todo_id, occurrence_date, scheduled_at, kind)
        VALUES (%s, %s, %s, 'repeat')
        ON CONFLICT DO NOTHING
        """,
        (todo_id, occurrence_date, at),
    ).rowcount == 1


# ─── 어르신 앱: T6 버튼 ──────────────────────────


def _reminder_for(conn, user: User, ref: str) -> dict:
    rid = from_ref("r", ref)
    row = None
    if rid is not None:
        row = conn.execute(
            """
            SELECT r.id, r.todo_id, r.occurrence_date, r.kind, t.kind AS todo_kind
              FROM reminders r JOIN todos t ON t.id = r.todo_id
             WHERE r.id = %s AND t.user_id = %s AND t.deleted_at IS NULL
            """,
            (rid, user.id),
        ).fetchone()
    if row is None:
        # 남의 알림·지운 할 일의 알림도 "없음"으로
        raise ApiError(404, "REMINDER_NOT_FOUND", "알림을 찾을 수 없습니다")
    return row


def snooze(conn, user: User, reminder_ref: str, now: datetime) -> dict:
    """10분 뒤에 다시 알려 줘요: 그 회차의 안 보낸 다시 알림을 누른 때부터 10분 뒤로. 다시 알림은 회차마다 한 번이라
    이미 보냈거나(다시 울린 화면) 대답해서 취소됐으면 409 REPEAT_NOT_AVAILABLE (화면에는 버튼이 없음).
    10분 뒤가 방해 금지 시간이면 409 QUIET_HOURS (앱이 "지금은 방해 금지 시간이라 다시 알려 드릴 수 없어요")."""
    r = _reminder_for(conn, user, reminder_ref)
    with conn.transaction():
        repeat = conn.execute(
            """
            SELECT id FROM reminders
             WHERE todo_id = %s AND occurrence_date = %s AND kind = 'repeat' AND status = 'scheduled'
             FOR UPDATE
            """,
            (r["todo_id"], r["occurrence_date"]),
        ).fetchone()
        if repeat is None:
            raise ApiError(409, "REPEAT_NOT_AVAILABLE", "다시 알림을 이미 보냈거나 대답하셨습니다")
        at = now + REPEAT_AFTER
        for _ in range(3):
            if user.is_quiet(at.astimezone(user.tz).time()):
                raise ApiError(409, "QUIET_HOURS", "지금은 방해 금지 시간이라 다시 알려 드릴 수 없어요")
            try:
                with conn.transaction():
                    conn.execute("UPDATE reminders SET scheduled_at = %s WHERE id = %s", (at, repeat["id"]))
                break
            except pg_errors.UniqueViolation:
                # 같은 할 일의 다른 줄이 꼭 그 시각에 있음 (reminders_one_time). 1분 밀어서 다시 (#90 A 재리뷰)
                at += timedelta(minutes=1)
        else:
            raise ApiError(409, "REPEAT_NOT_AVAILABLE", "다시 알림을 잡지 못했습니다")
    return {"reminder_id": to_ref("r", r["id"]), "repeat_reminder_id": to_ref("r", repeat["id"]),
            "repeat_at": iso(at, user)}


def acknowledge(conn, user: User, reminder_ref: str, now: datetime) -> dict:
    """알겠어요 (일정): 끝냄으로 적지 않고 그 회차의 다시 알림만 취소. 여러 번 눌러도 같음.

    일정에만 씀 (T6: 약·할 일은 "먹었어요"·"했어요"로 끝냄). 약 알림에 부르면 끝냄 기록 없이 다시 알림만
    없어지므로 400 (#90 A 재리뷰)."""
    r = _reminder_for(conn, user, reminder_ref)
    if r["todo_kind"] != "appointment":
        raise invalid("알겠어요는 일정 알림에만 씁니다")
    with conn.transaction():
        cancel_unsent(conn, r["todo_id"], r["occurrence_date"], kind="repeat")
    return {"reminder_id": to_ref("r", r["id"]), "acknowledged": True}
