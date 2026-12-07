"""할 일 (#44): 명세 1 등록 + 어르신 앱의 회차 목록·끝냄·되돌리기.

규칙은 할 일 mock(`tools/mocks/todo_mock.py`)과 같고, 저장만 DB(`todos`, `todo_completions`)로 합니다.
날짜·시각은 그 어르신의 시간대로 셈하고, 응답 시각도 그 시간대 오프셋으로 줍니다.
"""

import re
import uuid
from datetime import date, datetime, time, timedelta

from psycopg import errors as pg_errors

from .errors import ApiError, bad, invalid
from .ids import from_ref, to_ref
from .users import User

KINDS = {"appointment", "medication", "task"}
TIME_HINTS = {"morning", "noon", "evening", "bedtime"}
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
# 앱에서 끝내는 것만 받음. voice(말로 끝내기)는 명세 1에 완료 API가 생기면 (#77 정할 것 2)
COMPLETION_SOURCES = {"tap", "reminder_button"}

_TODO_COLUMNS = "id, user_id, kind, title, date, time, time_hint, repeat_freq, repeat_weekdays, repeat_until, created_at"


# ─── 검사 ───────────────────────────────────────


def require_uuid(value, field="request_id") -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise invalid(f"{field}는 UUID여야 합니다") from None


def one_of(value, choices) -> bool:
    """정해진 문자열 중 하나인지. 배열·객체는 set에 찾으면 TypeError(unhashable)라 문자열인지 먼저 봄."""
    return isinstance(value, str) and value in choices


def parse_date(value, field) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value, re.ASCII):
        raise invalid(f"{field}는 YYYY-MM-DD 형식이어야 합니다")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise invalid(f"{field}는 YYYY-MM-DD 형식이어야 합니다") from None


def parse_hhmm(value, field) -> time:
    # "+5:30", " 5:30"처럼 int()가 받는 모양을 막으려고 두 자리씩인지 먼저 봄
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value, re.ASCII):
        raise invalid(f"{field}는 HH:MM 형식이어야 합니다")
    h, m = int(value[:2]), int(value[3:])
    if h > 23 or m > 59:
        raise invalid(f"{field}는 HH:MM 형식이어야 합니다")
    return time(h, m)


def validate_new(body, user: User, now: datetime) -> dict:
    """명세 1 요청 검사. DB에 넣을 값을 돌려줌 (date가 없는 반복은 오늘로 채움)."""
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")
    if not one_of(body.get("kind"), KINDS):
        raise invalid("kind는 appointment / medication / task 중 하나여야 합니다")

    title = body.get("title")
    if not isinstance(title, str) or not title.strip():
        raise bad("MISSING_TITLE", "title이 필요합니다")
    if not isinstance(body.get("original_text"), str) or not body["original_text"]:
        raise invalid("original_text가 필요합니다")
    source = body.get("source")
    if not isinstance(source, dict):
        raise invalid("source가 필요합니다")

    repeat = body.get("repeat")
    freq = weekdays = None
    if repeat is not None:
        if not isinstance(repeat, dict) or not one_of(repeat.get("freq"), {"daily", "weekly"}):
            raise invalid('repeat.freq는 "daily" 또는 "weekly"여야 합니다')
        freq = repeat["freq"]
        if freq == "weekly":
            days = repeat.get("weekdays")
            if not isinstance(days, list) or not days or any(not one_of(d, WEEKDAYS) for d in days):
                raise invalid("weekly 반복에는 weekdays(MON~SUN)가 필요합니다")
            weekdays = sorted(set(days), key=WEEKDAYS.index)

    today = now.astimezone(user.tz).date()
    if body.get("date") is not None:
        the_date = parse_date(body["date"], "date")
    elif repeat is None:
        raise bad("MISSING_SCHEDULE", "반복이 아니면 date가 필요합니다")
    else:
        the_date = today  # 반복은 받은 날부터 (명세 1, DB todos.date = 시작일)

    hint = body.get("time_hint")
    if hint is not None and not one_of(hint, TIME_HINTS):
        raise invalid("time_hint는 morning / noon / evening / bedtime 중 하나여야 합니다")
    if body.get("time") is not None and hint is not None:
        raise invalid("time과 time_hint는 둘 중 하나만 보내야 합니다")
    at_time = parse_hhmm(body["time"], "time") if body.get("time") is not None else None

    if the_date < today:
        raise bad("INVALID_DATE", "date는 오늘 이후여야 합니다")
    clock = at_time or (user.hint_times[hint] if hint else None)
    if repeat is None and clock is not None and datetime.combine(the_date, clock, user.tz) < now:
        raise bad("INVALID_DATE", "이미 지난 시각입니다")

    def text_or_none(v):
        return v if isinstance(v, str) and v else None

    return {
        "kind": body["kind"],
        "title": title.strip(),
        "date": the_date,
        "time": at_time,
        "time_hint": hint,
        "repeat_freq": freq,
        "repeat_weekdays": weekdays,
        "original_text": body["original_text"],
        "conversation_id": text_or_none(source.get("conversation_id")),
        "message_id": text_or_none(source.get("message_id")),
    }


# ─── 회차 계산 ───────────────────────────────────


def clock_of(todo: dict, user: User) -> time | None:
    """그 할 일의 시각. time_hint는 그 사용자의 기본 시각. 시각 미정이면 None."""
    if todo["time"] is not None:
        return todo["time"]
    if todo["time_hint"] is not None:
        return user.hint_times[todo["time_hint"]]
    return None


def occurs_on(todo: dict, the_date: date) -> bool:
    """그날 회차가 있는지. 한 번짜리는 그날만, 반복은 시작일부터 (매주는 그 요일만)."""
    if todo["repeat_freq"] is None:
        return the_date == todo["date"]
    if the_date < todo["date"] or (todo["repeat_until"] is not None and the_date > todo["repeat_until"]):
        return False
    return todo["repeat_freq"] == "daily" or WEEKDAYS[the_date.weekday()] in (todo["repeat_weekdays"] or [])


def next_at(todo: dict, user: User, now: datetime) -> datetime | None:
    """다음 알림 시각 (명세 1 응답). 시각을 모르면 None."""
    clock = clock_of(todo, user)
    if clock is None:
        return None
    if todo["repeat_freq"] is None:
        return datetime.combine(todo["date"], clock, user.tz)
    start = max(todo["date"], now.astimezone(user.tz).date())
    for offset in range(8):
        d = start + timedelta(days=offset)
        at = datetime.combine(d, clock, user.tz)
        if occurs_on(todo, d) and at >= now:
            return at
    return None  # 반복이 끝남 (repeat_until)


def iso(at: datetime | None, user: User) -> str | None:
    """명세 공통: 사용자 시간대 오프셋을 붙인 ISO 시각 (초까지)."""
    return at.astimezone(user.tz).replace(microsecond=0).isoformat() if at else None


# ─── 명세 1: 등록 ────────────────────────────────


def _created_response(todo: dict, user: User) -> dict:
    # 재요청에도 "처음 결과 그대로"가 되게 만든 시각을 기준으로 다음 알림을 셈.
    # 단 time_hint의 시각(아침 08:00 등)은 지금 설정을 씀: 그 사이 어르신이 아침 시각을 바꿨으면
    # 재요청의 next_at도 바뀐 시각 (알림도 바뀐 시각에 울리므로 그게 맞음, README에 적음)
    at = next_at(todo, user, todo["created_at"])
    # reminder: 아직 알림 줄(reminders)을 만들지 않아서 항상 false. #47에서 알림 줄을 만들면 실제 값
    # (A가 "알림 맞춰 드렸어요"라고 잘못 말하지 않게)
    return {"todo_id": to_ref("t", todo["id"]), "title": todo["title"], "next_at": iso(at, user), "reminder": False}


def _by_request_id(conn, request_id: str) -> dict | None:
    # 지운 할 일(deleted_at)도 찾음 (일부러). 같은 request_id 재시도는 지운 뒤에도 "처음 결과 그대로" 200
    # (명세 공통 재시도 규칙, #92 제안 2). 새로 만들지 않으니 지운 할 일이 되살아나지 않음
    return conn.execute(f"SELECT {_TODO_COLUMNS} FROM todos WHERE request_id = %s", (request_id,)).fetchone()


def _same_request(existing: dict, user: User) -> tuple[int, dict]:
    if existing["user_id"] != user.id:
        # 다른 사람에게 쓴 request_id면 그 사람의 할 일을 돌려주지 않음
        raise invalid("request_id가 이미 다른 요청에 쓰였습니다")
    return 200, _created_response(existing, user)


def _dup_id(conn, user: User, v: dict) -> int | None:
    """todos_no_dup에 걸린 같은 할 일 (지운 것 빼고). 그 사이 지워졌으면 None"""
    row = conn.execute(
        """
        SELECT id FROM todos
         WHERE user_id = %s AND date = %s AND time IS NOT DISTINCT FROM %s
           AND time_hint IS NOT DISTINCT FROM %s AND title = %s AND deleted_at IS NULL
        """,
        (user.id, v["date"], v["time"], v["time_hint"], v["title"]),
    ).fetchone()
    return row["id"] if row else None


def create(conn, user: User, body, now: datetime, source_type: str = "voice") -> tuple[int, dict]:
    """(HTTP 상태, 응답). 같은 request_id면 (200, 처음 결과), 같은 할 일이 있으면 409 DUPLICATE_TODO."""
    rid = require_uuid(body.get("request_id") if isinstance(body, dict) else None)
    existing = _by_request_id(conn, rid)
    if existing:
        return _same_request(existing, user)

    v = validate_new(body, user, now)
    # 같은 할 일과 부딪쳤는데 그 사이 원래 할 일이 지워졌으면(그래서 찾지 못하면) 한 번 더 넣어 봄.
    # 409에 existing_todo_id: null을 주면 A가 없는 할 일을 "이미 등록돼 있어요"라고 말함 (#87 A 재리뷰)
    for attempt in range(3):
        try:
            with conn.transaction():
                row = conn.execute(
                    f"""
                    INSERT INTO todos (user_id, kind, title, date, time, time_hint, repeat_freq, repeat_weekdays,
                                       source_type, original_text, conversation_id, message_id, request_id,
                                       created_at)
                    VALUES (%(user_id)s, %(kind)s, %(title)s, %(date)s, %(time)s, %(time_hint)s, %(repeat_freq)s,
                            %(repeat_weekdays)s, %(source_type)s, %(original_text)s, %(conversation_id)s,
                            %(message_id)s, %(request_id)s, %(now)s)
                    RETURNING {_TODO_COLUMNS}
                    """,
                    {**v, "user_id": user.id, "source_type": source_type, "request_id": rid, "now": now},
                ).fetchone()
            break
        except pg_errors.UniqueViolation as e:
            constraint = e.diag.constraint_name
            if constraint == "todos_request_id_key":  # 같은 request_id가 동시에 두 번 온 경우
                return _same_request(_by_request_id(conn, rid), user)
            if constraint != "todos_no_dup":
                raise
            dup = _dup_id(conn, user, v)
            if dup is not None:
                raise ApiError(409, "DUPLICATE_TODO", "같은 할 일이 이미 등록되어 있습니다",
                               existing_todo_id=to_ref("t", dup)) from None
            if attempt == 2:
                raise
    # TODO(#47): 알림 줄(reminders) 예약은 알림 작업을 만들 때
    return 201, _created_response(row, user)


# ─── 어르신 앱: 회차 목록·끝냄·되돌리기 ─────────────


def occurrences(conn, user: User, the_date: date) -> list[dict]:
    """그날의 회차 목록 (T1). 시각 순, 시각 미정은 맨 뒤. 칸 이름은 명세 1과 같게 (DB 칸 이름은 쓰지 않음)."""
    todos = conn.execute(
        f"SELECT {_TODO_COLUMNS} FROM todos WHERE user_id = %s AND deleted_at IS NULL AND date <= %s",
        (user.id, the_date),
    ).fetchall()
    todos = [t for t in todos if occurs_on(t, the_date)]
    done = {
        r["todo_id"]: r["completed_at"]
        for r in conn.execute(
            "SELECT todo_id, completed_at FROM todo_completions WHERE occurrence_date = %s AND todo_id = ANY(%s)",
            (the_date, [t["id"] for t in todos]),
        ).fetchall()
    }
    rows = []
    for t in todos:
        clock = clock_of(t, user)
        at = datetime.combine(the_date, clock, user.tz) if clock else None
        rows.append({
            "todo_id": to_ref("t", t["id"]),
            "kind": t["kind"],
            "title": t["title"],
            "occurrence_date": the_date.isoformat(),
            "time": t["time"].strftime("%H:%M") if t["time"] else None,
            "time_hint": t["time_hint"],
            "repeat": {"freq": t["repeat_freq"], "weekdays": t["repeat_weekdays"]} if t["repeat_freq"] else None,
            "at": iso(at, user),
            "completed": t["id"] in done,
            "completed_at": iso(done.get(t["id"]), user),
            "_sort": (at is None, at.timestamp() if at else 0, t["id"]),
        })
    rows.sort(key=lambda r: r["_sort"])
    for r in rows:
        del r["_sort"]
    return rows


def _todo_for(conn, user: User, ref: str) -> dict:
    tid = from_ref("t", ref)
    row = None
    if tid is not None:
        row = conn.execute(
            f"SELECT {_TODO_COLUMNS} FROM todos WHERE id = %s AND user_id = %s AND deleted_at IS NULL",
            (tid, user.id),
        ).fetchone()
    if row is None:
        # 다른 사람의 할 일도 "없음"으로 (있는지 알려 주지 않음)
        raise ApiError(404, "TODO_NOT_FOUND", "할 일을 찾을 수 없습니다")
    return row


def _today_occurrence(todo: dict, value, user: User, now: datetime) -> date:
    the_date = parse_date(value, "occurrence_date")
    if the_date != now.astimezone(user.tz).date():
        # 내일 것을 미리 끝내거나 지난 회차를 고치지 않게 (#77 T1)
        raise bad("INVALID_DATE", "오늘 회차만 끝내거나 되돌릴 수 있습니다")
    if not occurs_on(todo, the_date):
        raise bad("INVALID_DATE", "이 할 일은 그날 회차가 없습니다")
    return the_date


def complete(conn, user: User, todo_ref: str, body, now: datetime) -> tuple[int, dict]:
    """오늘 회차를 끝냄. 처음이면 201, 이미 끝낸 회차면 (200, 처음 기록).

    중복은 DB UNIQUE(todo_id, occurrence_date)로 막습니다. todo_completions에 request_id 칸이 없어서
    request_id는 형식만 봅니다 (mock은 기억했지만 같은 회차 UNIQUE로 결과가 같음, #85).
    """
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")
    require_uuid(body.get("request_id"))
    todo = _todo_for(conn, user, todo_ref)
    if not one_of(body.get("source"), COMPLETION_SOURCES):
        raise invalid('source는 "tap" 또는 "reminder_button"이어야 합니다')
    the_date = _today_occurrence(todo, body.get("occurrence_date"), user, now)

    with conn.transaction():
        # 한 문장으로: 새로 넣거나, 이미 있으면 그 줄을 잠그고 처음 기록을 그대로 돌려줌.
        # DO NOTHING 뒤에 따로 SELECT하면 그 사이에 되돌리기(DELETE)가 끝나 None → 500이 될 수 있음 (PR #87 리뷰).
        # DO UPDATE는 겹친 줄이 동시에 지워지면 PostgreSQL이 INSERT를 다시 시도함. 바꾸는 값은 없음 (todo_id 그대로)
        row = conn.execute(
            """
            INSERT INTO todo_completions (todo_id, occurrence_date, completed_at, source)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (todo_id, occurrence_date, occurrence_time) DO UPDATE SET todo_id = EXCLUDED.todo_id
            RETURNING completed_at, source, (xmax = 0) AS inserted
            """,
            (todo["id"], the_date, now.replace(microsecond=0), body["source"]),
        ).fetchone()
        status = 201 if row["inserted"] else 200  # xmax = 0: 이 문장이 새로 넣은 줄
        # 끝낸 회차의 안 보낸 알림(미리·정각·다시)은 모두 취소 (#77 "B 서버에 필요한 것")
        conn.execute(
            "UPDATE reminders SET status = 'canceled' WHERE todo_id = %s AND occurrence_date = %s AND status = 'scheduled'",
            (todo["id"], the_date),
        )
    return status, {
        "todo_id": to_ref("t", todo["id"]),
        "occurrence_date": the_date.isoformat(),
        "completed": True,
        "completed_at": iso(row["completed_at"], user),
        "source": row["source"],
    }


def uncomplete(conn, user: User, todo_ref: str, occurrence_date, now: datetime) -> tuple[int, dict]:
    """끝냄 되돌리기 (T2, 오늘 회차만). 기록이 없어도 200 (여러 번 눌러도 같음). 취소한 알림은 되살리지 않음."""
    todo = _todo_for(conn, user, todo_ref)
    the_date = _today_occurrence(todo, occurrence_date, user, now)
    with conn.transaction():
        conn.execute("DELETE FROM todo_completions WHERE todo_id = %s AND occurrence_date = %s", (todo["id"], the_date))
    return 200, {"todo_id": to_ref("t", todo["id"]), "occurrence_date": the_date.isoformat(),
                 "completed": False, "completed_at": None}
