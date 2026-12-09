"""할 일 (#44): 명세 1 등록 + 어르신 앱의 회차 목록·상세·손으로 추가·고치기·지우기·끝냄·되돌리기.

규칙은 할 일 mock(`tools/mocks/todo_mock.py`)과 같고, 저장만 DB(`todos`, `todo_completions`)로 합니다.
날짜·시각은 그 어르신의 시간대로 셈하고, 응답 시각도 그 시간대 오프셋으로 줍니다.
"""

import re
import uuid
from datetime import date, datetime, time, timedelta

from psycopg import errors as pg_errors

from . import reminders
from .errors import ApiError, bad, invalid
from .ids import from_ref, to_ref
from .occurrences import WEEKDAYS, clock_of, occurs_on
from .users import User

KINDS = {"appointment", "medication", "task"}
TIME_HINTS = {"morning", "noon", "evening", "bedtime"}
# 앱에서 끝내는 것만 받음. voice(말로 끝내기)는 명세 1에 완료 API가 생기면 (#77 정할 것 2)
COMPLETION_SOURCES = {"tap", "reminder_button"}

_TODO_COLUMNS = "id, user_id, kind, title, date, time, time_hint, repeat_freq, repeat_weekdays, repeat_until, created_at"
# 상세(T2)에만: 말로 등록한 것의 근거 발화는 어르신 본인에게만 보임 (명세 공통 "민감정보")
_DETAIL_COLUMNS = _TODO_COLUMNS + ", source_type, original_text"
# 고치기(PATCH)로 바꿀 수 있는 칸. 이름은 명세 1과 같게
EDITABLE = ("kind", "title", "date", "time", "time_hint", "repeat")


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


def parse_kind(value) -> str:
    # 배열·객체는 set에 넣을 수 없어 `in`이 TypeError(500)가 되므로 문자열인지 먼저 봄
    if not isinstance(value, str) or value not in KINDS:
        raise invalid("kind는 appointment / medication / task 중 하나여야 합니다")
    return value


def parse_title(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise bad("MISSING_TITLE", "title이 필요합니다")
    return value.strip()


def parse_repeat(repeat) -> tuple[str | None, list[str] | None]:
    """명세 1 repeat → (repeat_freq, repeat_weekdays). null이면 한 번짜리."""
    if repeat is None:
        return None, None
    freq = repeat.get("freq") if isinstance(repeat, dict) else None
    if not isinstance(freq, str) or freq not in {"daily", "weekly"}:
        raise invalid('repeat.freq는 "daily" 또는 "weekly"여야 합니다')
    if freq == "daily":
        return "daily", None
    days = repeat.get("weekdays")
    if not isinstance(days, list) or not days or any(not isinstance(d, str) or d not in WEEKDAYS for d in days):
        raise invalid("weekly 반복에는 weekdays(MON~SUN)가 필요합니다")
    return "weekly", sorted(set(days), key=WEEKDAYS.index)


def parse_clock(at, hint) -> tuple[time | None, str | None]:
    """time·time_hint → (time, time_hint). 둘 다 null이면 시각 미정 (알림 없음)."""
    if hint is not None and (not isinstance(hint, str) or hint not in TIME_HINTS):
        raise invalid("time_hint는 morning / noon / evening / bedtime 중 하나여야 합니다")
    if at is not None and hint is not None:
        raise invalid("time과 time_hint는 둘 중 하나만 보내야 합니다")
    return (parse_hhmm(at, "time") if at is not None else None), hint


def check_not_past(the_date: date, at_time: time | None, hint: str | None, freq: str | None, user: User,
                   now: datetime) -> None:
    """INVALID_DATE: 날짜가 오늘 전이거나, 한 번짜리인데 그 시각이 이미 지남 (반복은 다음 회차부터 울려서 괜찮음)."""
    if the_date < now.astimezone(user.tz).date():
        raise bad("INVALID_DATE", "date는 오늘 이후여야 합니다")
    clock = at_time or (user.hint_times[hint] if hint else None)
    if freq is None and clock is not None and datetime.combine(the_date, clock, user.tz) < now:
        raise bad("INVALID_DATE", "이미 지난 시각입니다")


def validate_new(body, user: User, now: datetime, *, manual: bool = False) -> dict:
    """명세 1 요청 검사. DB에 넣을 값을 돌려줌 (date가 없는 반복은 오늘로 채움).

    manual: 앱에서 손으로 추가(T3). 근거 발화(original_text)·대화 출처(source)가 없음.
    """
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")
    kind = parse_kind(body.get("kind"))
    title = parse_title(body.get("title"))
    source = {}
    if not manual:
        if not isinstance(body.get("original_text"), str) or not body["original_text"]:
            raise invalid("original_text가 필요합니다")
        source = body.get("source")
        if not isinstance(source, dict):
            raise invalid("source가 필요합니다")

    freq, weekdays = parse_repeat(body.get("repeat"))
    if body.get("date") is not None:
        the_date = parse_date(body["date"], "date")
    elif freq is None:
        raise bad("MISSING_SCHEDULE", "반복이 아니면 date가 필요합니다")
    else:
        the_date = now.astimezone(user.tz).date()  # 반복은 받은 날부터 (명세 1, DB todos.date = 시작일)
    at_time, hint = parse_clock(body.get("time"), body.get("time_hint"))
    check_not_past(the_date, at_time, hint, freq, user, now)

    def text_or_none(v):
        return v if isinstance(v, str) and v else None

    return {
        "kind": kind,
        "title": title,
        "date": the_date,
        "time": at_time,
        "time_hint": hint,
        "repeat_freq": freq,
        "repeat_weekdays": weekdays,
        "original_text": None if manual else body["original_text"],
        "conversation_id": text_or_none(source.get("conversation_id")),
        "message_id": text_or_none(source.get("message_id")),
    }


# ─── 회차 계산 ───────────────────────────────────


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


def _reminder_set(conn, todo: dict, at: datetime | None, user: User) -> bool:
    """응답의 `reminder`: 다음 알림(`next_at`)이 실제로 예약됐는지.

    오늘·내일 회차면 그 회차의 정한 시각(due) 줄이 있는지 봄 (보냈거나 취소된 줄도 셈: 재요청에도 처음 결과 그대로).
    모레 이후 회차는 줄을 아직 만들지 않고 보내는 스레드가 날마다 채우므로 true. 시각을 모르면 false.
    """
    if at is None:
        return False
    created_day = todo["created_at"].astimezone(user.tz).date()
    if at.astimezone(user.tz).date() >= created_day + timedelta(days=reminders.HORIZON_DAYS):
        return True
    return conn.execute(
        "SELECT 1 FROM reminders WHERE todo_id = %s AND occurrence_date = %s AND kind = 'due' LIMIT 1",
        (todo["id"], at.astimezone(user.tz).date()),
    ).fetchone() is not None


def _created_response(conn, todo: dict, user: User, delivers: bool) -> dict:
    # 재요청에도 "처음 결과 그대로"가 되게 만든 시각을 기준으로 다음 알림을 셈.
    # 단 time_hint의 시각(아침 08:00 등)은 지금 설정을 씀: 그 사이 어르신이 아침 시각을 바꿨으면
    # 재요청의 next_at도 바뀐 시각 (알림도 바뀐 시각에 울리므로 그게 맞음, README에 적음)
    at = next_at(todo, user, todo["created_at"])
    return {"todo_id": to_ref("t", todo["id"]), "title": todo["title"], "next_at": iso(at, user),
            # 폰에 실제로 보내는 발송기가 없으면 false: A가 "알려 드릴게요"라고 하지 않게 (#90 A 재리뷰)
            "reminder": delivers and _reminder_set(conn, todo, at, user)}


def _by_request_id(conn, request_id: str) -> dict | None:
    # 지운 할 일(deleted_at)도 찾음 (일부러). 같은 request_id 재시도는 지운 뒤에도 "처음 결과 그대로" 200
    # (명세 공통 재시도 규칙, #92 제안 2). 새로 만들지 않으니 지운 할 일이 되살아나지 않음
    return conn.execute(f"SELECT {_TODO_COLUMNS} FROM todos WHERE request_id = %s", (request_id,)).fetchone()


def _same_request(conn, existing: dict, user: User, delivers: bool) -> tuple[int, dict]:
    if existing["user_id"] != user.id:
        # 다른 사람에게 쓴 request_id면 그 사람의 할 일을 돌려주지 않음
        raise invalid("request_id가 이미 다른 요청에 쓰였습니다")
    return 200, _created_response(conn, existing, user, delivers)


def _dup_id(conn, user: User, v: dict) -> int | None:
    """todos_no_dup에 걸린 같은 한 번짜리 (지운 것 빼고). 그 사이 지워졌으면 None"""
    row = conn.execute(
        """
        SELECT id FROM todos
         WHERE user_id = %s AND date = %s AND time IS NOT DISTINCT FROM %s
           AND time_hint IS NOT DISTINCT FROM %s AND title = %s AND deleted_at IS NULL AND repeat_freq IS NULL
        """,
        (user.id, v["date"], v["time"], v["time_hint"], v["title"]),
    ).fetchone()
    return row["id"] if row else None


def _repeat_dup_id(conn, user: User, v: dict, today: date, exclude_id: int | None = None) -> int | None:
    """같은 반복 (명세 1 "같은 할 일로 보는 기준", #92). 시작일은 보지 않고 끝나지 않은 반복끼리 비교.

    "끝나지 않음"은 날짜에 따라 바뀌어 유니크 인덱스로 못 막으므로 여기서 확인. 같은 사용자의 요청이 동시에 와도
    하나만 들어가게 트랜잭션이 끝날 때까지 사용자별 잠금을 잡음. repeat_weekdays는 늘 MON~SUN 순서로 저장해서 그대로 비교.
    """
    # 키를 이 기능 이름으로 섞어서, 다른 기능이 같은 숫자(사용자·할 일 id)로 잡는 잠금과 겹치지 않게
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('todos_dup', %s))", (user.id,))
    row = conn.execute(
        """
        SELECT id FROM todos
         WHERE user_id = %s AND deleted_at IS NULL AND id IS DISTINCT FROM %s
           AND repeat_freq = %s AND repeat_weekdays IS NOT DISTINCT FROM %s
           AND time IS NOT DISTINCT FROM %s AND time_hint IS NOT DISTINCT FROM %s AND title = %s
           AND (repeat_until IS NULL OR repeat_until >= %s)
         ORDER BY id LIMIT 1
        """,
        (user.id, exclude_id, v["repeat_freq"], v["repeat_weekdays"], v["time"], v["time_hint"], v["title"], today),
    ).fetchone()
    return row["id"] if row else None


def _duplicate(dup_id: int) -> ApiError:
    """409 DUPLICATE_TODO + 겹친 할 일 ID."""
    return ApiError(409, "DUPLICATE_TODO", "같은 할 일이 이미 등록되어 있습니다", existing_todo_id=to_ref("t", dup_id))


def create(conn, user: User, body, now: datetime, source_type: str = "voice", *,
           delivers: bool = False) -> tuple[int, dict]:
    """(HTTP 상태, 응답). 같은 request_id면 (200, 처음 결과), 같은 할 일이 있으면 409 DUPLICATE_TODO."""
    rid = require_uuid(body.get("request_id") if isinstance(body, dict) else None)
    existing = _by_request_id(conn, rid)
    if existing:
        return _same_request(conn, existing, user, delivers)

    v = validate_new(body, user, now, manual=source_type == "manual")
    # 같은 할 일과 부딪쳤는데 그 사이 원래 할 일이 지워졌으면(그래서 찾지 못하면) 한 번 더 넣어 봄.
    # 409에 existing_todo_id: null을 주면 A가 없는 할 일을 "이미 등록돼 있어요"라고 말함 (#87 A 재리뷰)
    for attempt in range(3):
        try:
            with conn.transaction():
                if v["repeat_freq"] is not None:
                    dup = _repeat_dup_id(conn, user, v, now.astimezone(user.tz).date())
                    if dup is not None:
                        # 잠금을 기다리는 사이 같은 request_id의 첫 요청이 커밋됐으면 찾은 것은 그 할 일.
                        # 409가 아니라 처음 결과 200 (#107 A 재리뷰)
                        again = _by_request_id(conn, rid)
                        if again:
                            return _same_request(conn, again, user, delivers)
                        raise _duplicate(dup)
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
                # 오늘·내일 회차의 정한 시각 알림 (#47). 할 일과 같이 커밋해서, 같은 request_id 재요청이 할 일만 보고
                # 알림 줄은 못 본 채 reminder: false를 돌려주는 일이 없게
                reminders.plan(conn, row, user, now)
            break
        except pg_errors.UniqueViolation as e:
            constraint = e.diag.constraint_name
            if constraint == "todos_request_id_key":  # 같은 request_id가 동시에 두 번 온 경우
                return _same_request(conn, _by_request_id(conn, rid), user, delivers)
            if constraint != "todos_no_dup":
                raise
            dup = _dup_id(conn, user, v)
            if dup is not None:
                raise _duplicate(dup) from None
            if attempt == 2:
                raise
    return 201, _created_response(conn, row, user, delivers)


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


def _todo_for(conn, user: User, ref: str, columns: str = _TODO_COLUMNS, lock: bool = False) -> dict:
    tid = from_ref("t", ref)
    row = None
    if tid is not None:
        row = conn.execute(
            f"SELECT {columns} FROM todos WHERE id = %s AND user_id = %s AND deleted_at IS NULL"
            + (" FOR UPDATE" if lock else ""),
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
        reminders.cancel_unsent(conn, todo["id"], the_date)
    return status, {
        "todo_id": to_ref("t", todo["id"]),
        "occurrence_date": the_date.isoformat(),
        "completed": True,
        "completed_at": iso(row["completed_at"], user),
        "source": row["source"],
    }


def uncomplete(conn, user: User, todo_ref: str, occurrence_date, now: datetime) -> tuple[int, dict]:
    """끝냄 되돌리기 (T2, 오늘 회차만). 기록이 없어도 200 (여러 번 눌러도 같음).

    끝낼 때 취소한 정한 시각 알림은 아직 그 시각 전이면 다시 예약 (잘못 눌러 저녁 약 알림을 잃지 않게).
    이미 울린 회차와 다시 알림(repeat)은 되살리지 않음.
    """
    todo = _todo_for(conn, user, todo_ref)
    the_date = _today_occurrence(todo, occurrence_date, user, now)
    with conn.transaction():
        conn.execute("DELETE FROM todo_completions WHERE todo_id = %s AND occurrence_date = %s", (todo["id"], the_date))
        reminders.plan(conn, todo, user, now)
    return 200, {"todo_id": to_ref("t", todo["id"]), "occurrence_date": the_date.isoformat(),
                 "completed": False, "completed_at": None}


# ─── 어르신 앱: 상세·고치기·지우기 (T2~T4) ────────────


def _upcoming_at(todo: dict, user: User, now: datetime, done: set[date]) -> datetime | None:
    """다음에 알릴 시각: 지금 뒤의 회차 중 안 끝낸 첫 회차. 시각 미정이거나 남은 회차가 없으면 None."""
    clock = clock_of(todo, user)
    if clock is None:
        return None
    start = max(todo["date"], now.astimezone(user.tz).date())
    for offset in range(1 if todo["repeat_freq"] is None else 15):  # 매주 반복도 오늘 회차를 끝냈으면 다음 주까지
        d = start + timedelta(days=offset)
        at = datetime.combine(d, clock, user.tz)
        if occurs_on(todo, d) and at >= now and d not in done:
            return at
    return None


def detail(conn, user: User, todo_ref: str, now: datetime, delivers: bool = False) -> dict:
    """할 일 상세 (T2). 칸 이름은 명세 1·회차 목록과 같게.

    - clock: 그 할 일의 시각 (time_hint는 그 사람의 기본 시각으로 바꾼 값). null이면 시각 미정 → 알림 없음
    - next_at: 다음에 알릴 시각 (끝낸 회차·지난 시각은 건너뜀). reminders 줄은 오늘·내일 것만 있어서 회차로 셈
    - today: 오늘 회차가 있으면 끝냈는지 (되돌리기 버튼)
    - week: 반복 할 일만. 이번 주 월~일 날마다 회차가 있는지(occurs)와 끝냈는지 (✔ · 빈칸은 앱이 그림)
    - spoken: 말로 등록한 것만. 근거 발화와 등록한 날 (본인에게만, 로그에 남기지 않음)
    - reminder: next_at에 폰으로 실제 알림이 가는지. 폰에 보내는 발송기가 없으면(`log`·`off`) 늘 false.
      앱이 "소리로 알려 드려요"라고 해도 되는지를 이걸로 정함 (#96 A 리뷰, 등록 응답의 reminder와 같은 뜻)
    """
    todo = _todo_for(conn, user, todo_ref, _DETAIL_COLUMNS)
    today = now.astimezone(user.tz).date()
    monday = today - timedelta(days=today.weekday())
    done = {
        r["occurrence_date"]: r["completed_at"]
        for r in conn.execute(
            "SELECT occurrence_date, completed_at FROM todo_completions"
            " WHERE todo_id = %s AND occurrence_date BETWEEN %s AND %s",
            (todo["id"], min(monday, today), today + timedelta(days=14)),
        ).fetchall()
    }
    clock = clock_of(todo, user)

    today_block = None
    if occurs_on(todo, today):
        today_block = {
            "occurrence_date": today.isoformat(),
            "at": iso(datetime.combine(today, clock, user.tz) if clock else None, user),
            "completed": today in done,
            "completed_at": iso(done.get(today), user),
        }
    week = None
    if todo["repeat_freq"] is not None:
        days = [monday + timedelta(days=i) for i in range(7)]
        # 요일을 바꾸면 회차가 없어진 날에 예전 완료 기록이 남음. 앱이 그릴 수 없는 {occurs: false, completed: true}가
        # 되지 않게 회차가 있는 날만 끝냄으로 봄
        week = [{"date": d.isoformat(), "occurs": occurs_on(todo, d), "completed": occurs_on(todo, d) and d in done}
                for d in days]
    spoken = None
    if todo["source_type"] == "voice" and todo["original_text"]:
        spoken = {"original_text": todo["original_text"],
                  "said_on": todo["created_at"].astimezone(user.tz).date().isoformat()}

    next_at = _upcoming_at(todo, user, now, set(done))
    return {
        "todo_id": to_ref("t", todo["id"]),
        "kind": todo["kind"],
        "title": todo["title"],
        "date": todo["date"].isoformat(),  # 한 번짜리: 그날, 반복: 시작일
        "time": todo["time"].strftime("%H:%M") if todo["time"] else None,
        "time_hint": todo["time_hint"],
        "repeat": {"freq": todo["repeat_freq"], "weekdays": todo["repeat_weekdays"]} if todo["repeat_freq"] else None,
        "source_type": todo["source_type"],
        "clock": clock.strftime("%H:%M") if clock else None,
        "next_at": iso(next_at, user),
        "reminder": delivers and next_at is not None,
        "today": today_block,
        "week": week,
        "spoken": spoken,
    }


def update(conn, user: User, todo_ref: str, body, now: datetime, delivers: bool = False) -> dict:
    """고치기 (T3). 보낸 칸만 바꾸고 상세(T2)와 같은 모양을 돌려줌.

    - time·time_hint는 한 묶음: 둘 중 하나라도 보내면 둘 다 그 값으로 (안 보낸 쪽은 null). 둘 다 null이면 시각 미정
    - date: 한 번짜리는 그날, 반복은 시작일. 바꾸면 오늘 이후여야 함 (편집 폼이 그대로 보낸 지난 날짜는 괜찮음).
      반복을 안 바꾸고 시각만 고치면 시작일은 그대로 (지난 회차·완료 기록을 그대로 두려고).
      한 번짜리를 반복으로 바꾸면 날짜를 안 바꿔도 오늘 이후부터
    - "바뀜"은 보낸 칸이 아니라 저장된 값과 다른지로 봄
    - 날짜·시각·반복이 바뀌면 한 번짜리는 지난 시각이 아니어야 하고(INVALID_DATE), 안 보낸 알림은 모두 취소한 뒤 다시 예약
    - 반복 종료일(repeat_until)은 반복을 끌 때만 지움 (PATCH로는 다시 넣을 수 없어서 시각·요일만 고칠 때는 그대로)
    - 같은 할 일이 이미 있으면 409 DUPLICATE_TODO (등록과 같은 기준). 반복은 비교 칸(제목·시각·주기·요일)이
      바뀔 때만 보고, 끝난 반복이면 보지 않음 (종류·시작일만 바꾸면 검사 안 함)
    - 이미 끝난 반복(repeat_until < 오늘)의 일정을 바꾸면 409 REPEAT_ENDED. 제목·종류는 고칠 수 있음
    """
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")
    if not any(k in body for k in EDITABLE):
        raise invalid("바꿀 값이 없습니다 (kind, title, date, time, time_hint, repeat)")
    with conn.transaction():
        old = _todo_for(conn, user, todo_ref, lock=True)
        today = now.astimezone(user.tz).date()
        v = {k: old[k] for k in ("kind", "title", "date", "time", "time_hint", "repeat_freq", "repeat_weekdays")}
        if "kind" in body:
            v["kind"] = parse_kind(body["kind"])
        if "title" in body:
            v["title"] = parse_title(body["title"])
        if "repeat" in body:
            v["repeat_freq"], v["repeat_weekdays"] = parse_repeat(body["repeat"])
        if "time" in body or "time_hint" in body:
            v["time"], v["time_hint"] = parse_clock(body.get("time"), body.get("time_hint"))
        if "date" in body:
            if body["date"] is None:
                raise invalid("date는 비울 수 없습니다")
            v["date"] = parse_date(body["date"], "date")
        repeat_changed = (v["repeat_freq"], v["repeat_weekdays"]) != (old["repeat_freq"], old["repeat_weekdays"])
        if v["repeat_freq"] is not None and repeat_changed and v["date"] == old["date"]:
            # 반복을 새로 켜거나 주기·요일을 바꿨는데 날짜는 그대로(안 보냈거나 그대로 보냄)면 오늘부터.
            # 시작일을 두면 새 요일이 지난 날에도 적용돼 원래 할 날이 아니던 날에 "안 함(·)"이 찍힘 (#89 A 재리뷰).
            # 지난 완료 기록은 지우지 않음
            v["date"] = max(old["date"], today)

        schedule = ("date", "time", "time_hint", "repeat_freq", "repeat_weekdays")
        rescheduled = any(v[k] != old[k] for k in schedule)
        # 보낸 칸이 아니라 바뀐 날짜만 검사 (편집 폼은 안 바꾼 지난 시작일도 같이 보냄).
        # 반복의 시작일을 그대로 두고 시각·요일만 고친 것은 지난 시작일이어도 됨 (지난 회차를 지우지 않으려고)
        if rescheduled and (v["date"] != old["date"] or v["repeat_freq"] is None):
            check_not_past(v["date"], v["time"], v["time_hint"], v["repeat_freq"], user, now)
        # 반복을 끌 때만 종료일을 지움. 시각·요일·시작일을 고쳐도 그대로 (PATCH로는 다시 넣을 수 없음)
        repeat_until = None if v["repeat_freq"] is None else old["repeat_until"]
        if repeat_until is not None and v["date"] > repeat_until:
            if repeat_until < today:
                # 이미 끝난 반복. 날짜를 안 보냈는데 시작일이 오늘로 옮겨져 걸린 것이라 "지난 날짜"가 아님 (#89 A 재리뷰 2)
                raise ApiError(409, "REPEAT_ENDED", "이미 끝난 반복 할 일이라 일정을 바꿀 수 없습니다")
            # 끝나는 날보다 뒤에 시작하면 회차가 하나도 없어 모든 목록에서 사라짐 (#89 A 재리뷰)
            raise bad("INVALID_DATE", "반복이 끝나는 날보다 뒤에 시작할 수 없습니다")

        # 반복은 코드에서 확인 (한 번짜리는 아래 todos_no_dup). 끝난 반복은 비교 대상이 아니라서 자기가 끝났으면 안 봄.
        # 비교 칸이 그대로면(종류·시작일만 바꿈) 보지 않음 (이 기준 전에 다른 날 등록돼 이미 겹쳐 있던 반복도 고칠 수 있게)
        same_key = ("title", "time", "time_hint", "repeat_freq", "repeat_weekdays")
        if (v["repeat_freq"] is not None and (repeat_until is None or repeat_until >= today)
                and any(v[k] != old[k] for k in same_key)):
            dup = _repeat_dup_id(conn, user, v, today, exclude_id=old["id"])
            if dup is not None:
                raise _duplicate(dup)

        # 부딪친 할 일이 그 사이 지워졌으면 다시 해 봄 (등록과 같음, #87 A 재리뷰)
        for attempt in range(3):
            try:
                with conn.transaction():
                    conn.execute(
                        """
                        UPDATE todos
                           SET kind = %(kind)s, title = %(title)s, date = %(date)s, time = %(time)s,
                               time_hint = %(time_hint)s, repeat_freq = %(repeat_freq)s,
                               repeat_weekdays = %(repeat_weekdays)s,
                               repeat_until = %(repeat_until)s, updated_at = %(now)s
                         WHERE id = %(id)s
                        """,
                        {**v, "repeat_until": repeat_until, "now": now, "id": old["id"]},
                    )
                break
            except pg_errors.UniqueViolation as e:
                if e.diag.constraint_name != "todos_no_dup":
                    raise
                dup = _dup_id(conn, user, v)
                if dup is not None:
                    raise _duplicate(dup) from None
                if attempt == 2:
                    raise
        if rescheduled:
            # 안 보낸 알림은 모두 취소하고 새 날짜·시각으로 다시 예약 (그 회차가 이미 울렸으면 그날은 다시 안 울림)
            reminders.cancel_unsent(conn, old["id"])
            reminders.plan(conn, _todo_for(conn, user, todo_ref), user, now)
    return detail(conn, user, todo_ref, now, delivers)


def delete(conn, user: User, todo_ref: str, now: datetime) -> dict:
    """지우기 (T4). deleted_at만 채우고(지난 완료 기록은 남음) 안 보낸 알림을 취소.

    이미 지운 자기 할 일을 다시 지우면 200 (앱이 응답을 못 받고 다시 보낼 때). 남의 것·없는 것은 404.
    """
    tid = from_ref("t", todo_ref)
    # 잠금(FOR UPDATE)이 지우기 끝까지 가도록 트랜잭션 안에서 읽음 (autocommit이면 SELECT 뒤에 바로 풀림)
    with conn.transaction():
        row = None
        if tid is not None:
            row = conn.execute(
                "SELECT id, deleted_at FROM todos WHERE id = %s AND user_id = %s FOR UPDATE", (tid, user.id)
            ).fetchone()
        if row is None:
            raise ApiError(404, "TODO_NOT_FOUND", "할 일을 찾을 수 없습니다")
        if row["deleted_at"] is None:
            conn.execute("UPDATE todos SET deleted_at = %s, updated_at = %s WHERE id = %s", (now, now, row["id"]))
            reminders.cancel_unsent(conn, row["id"])
    return {"todo_id": to_ref("t", row["id"]), "deleted": True}
