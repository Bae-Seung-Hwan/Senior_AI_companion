"""할 일 등록 API mock (명세 1, #45) + 어르신 앱용 할 일 API (가칭, #46)

A가 B의 실제 서버를 기다리지 않고 "말로 할 일 등록" 흐름을 개발할 수 있게 하는 가짜 서버.
docs/api-contracts.md 1번 형식을 따른다. 데이터는 메모리에만 저장하고, 끄면 사라진다.
/senior/... 는 명세(A ↔ B) 밖의 B 앱 API로, docs/screens/senior-todos.md "B 서버에 필요한 것" 표의 가칭을 따른다.
표준 라이브러리만 사용하므로 설치할 것이 없다.

사용법:
    python tools/mocks/todo_mock.py                 # http://127.0.0.1:8045
    python tools/mocks/todo_mock.py --port 9000
    python tools/mocks/todo_mock.py --host 0.0.0.0  # 같은 와이파이의 실기기에서 접속할 때

엔드포인트:
    POST /todos             할 일 등록 (명세 1)
    GET  /todos?user_id=…   등록된 할 일 보기 (mock 전용, 확인용)
    GET  /senior/todos?user_id=…&date=…                    그날의 회차 목록 (T1, 앱용)
    POST /senior/todos/{todo_id}/completions               오늘 회차 끝냄 (T1 "먹었어요", 앱용)
    DELETE /senior/todos/{todo_id}/completions/{날짜}?user_id=…   끝냄 되돌리기 (T2, 앱용)
    GET  /health            살아 있는지 확인

테스트용 헤더 (mock 전용, 명세에는 없음):
    X-Mock-Fail: 500        5xx 응답을 강제로 돌려줌 → A의 재시도 정책 확인
    X-Mock-Delay: 3         응답을 3초 늦춤 → 시간 초과 처리 확인
"""

import re
import threading
from datetime import date, datetime, timedelta

from _common import KST, ApiError, MockHandler, invalid, require_user, require_uuid, run

# 끝냄 기록을 남기는 곳 (DB todo_completions.source). 앱에서 오는 것만 받는다.
# voice(말로 끝내기)는 명세 1에 완료 API가 생기면 (#77 "정할 것" 2번), guardian_assist는 MVP 이후
COMPLETION_SOURCES = {"tap", "reminder_button"}

KINDS = {"appointment", "medication", "task"}
TIME_HINTS = {"morning", "noon", "evening", "bedtime"}
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

# time_hint → 기본 시각. 실제 값은 회의에서 정하고, 나중에는 사용자별로 바꿀 수 있게 한다 (#39, #43)
DEFAULT_HINT_TIMES = {"morning": "08:00", "noon": "12:00", "evening": "18:00", "bedtime": "21:00"}


def bad(code, message):
    return ApiError(400, code, message)


def parse_date(value, field):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise invalid(f"{field}는 YYYY-MM-DD 형식이어야 합니다") from None


def parse_hhmm(value, field):
    # int()는 "+5:30", " 5:30"도 받으므로 숫자 두 자리씩인지 먼저 거른다
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value, re.ASCII):
        raise bad("INVALID_REQUEST", f"{field}는 HH:MM 형식이어야 합니다")
    try:
        hh, mm = value.split(":")
        h, m = int(hh), int(mm)
        if len(hh) == 2 and len(mm) == 2 and 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except (AttributeError, ValueError):
        pass
    raise invalid(f"{field}는 HH:MM 형식이어야 합니다")


def validate(body, now):
    """요청을 검사하고 (date, (시, 분) 또는 None, repeat) 을 돌려준다."""
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")

    require_uuid(body.get("request_id"))
    require_user(body.get("user_id"))

    if body.get("kind") not in KINDS:
        raise invalid("kind는 appointment / medication / task 중 하나여야 합니다")

    title = body.get("title")
    if not isinstance(title, str) or not title.strip():
        raise bad("MISSING_TITLE", "title이 필요합니다")

    if not isinstance(body.get("original_text"), str) or not body["original_text"]:
        raise invalid("original_text가 필요합니다")
    if not isinstance(body.get("source"), dict):
        raise invalid("source가 필요합니다")

    repeat = body.get("repeat")
    if repeat is not None:
        if not isinstance(repeat, dict) or repeat.get("freq") not in {"daily", "weekly"}:
            raise invalid('repeat.freq는 "daily" 또는 "weekly"여야 합니다')
        if repeat["freq"] == "weekly":
            days = repeat.get("weekdays")
            if not isinstance(days, list) or not days or any(d not in WEEKDAYS for d in days):
                raise invalid("weekly 반복에는 weekdays(MON~SUN)가 필요합니다")

    the_date = None
    if body.get("date") is not None:
        the_date = parse_date(body["date"], "date")
    elif repeat is None:
        raise bad("MISSING_SCHEDULE", "반복이 아니면 date가 필요합니다")

    hint = body.get("time_hint")
    if hint is not None and hint not in TIME_HINTS:
        raise invalid("time_hint는 morning / noon / evening / bedtime 중 하나여야 합니다")

    if body.get("time") is not None and hint is not None:
        raise invalid("time과 time_hint는 둘 중 하나만 보내야 합니다")

    hm = None
    if body.get("time") is not None:
        hm = parse_hhmm(body["time"], "time")
    elif hint is not None:
        hm = parse_hhmm(DEFAULT_HINT_TIMES[hint], "time_hint")

    today = now.date()
    if the_date is not None and the_date < today:
        raise bad("INVALID_DATE", "date는 오늘 이후여야 합니다")
    if repeat is None and hm is not None:
        at = datetime(the_date.year, the_date.month, the_date.day, *hm, tzinfo=KST)
        if at < now:
            raise bad("INVALID_DATE", "이미 지난 시각입니다")

    return the_date, hm, repeat


def next_at(the_date, hm, repeat, now):
    """다음 알림 시각. 시각을 모르면 None (알림 없음)."""
    if hm is None:
        return None
    start = the_date or now.date()
    if repeat is None:
        return datetime(start.year, start.month, start.day, *hm, tzinfo=KST)
    days = set(repeat.get("weekdays") or WEEKDAYS)  # daily = 모든 요일
    for offset in range(8):
        d = max(start, now.date()) + timedelta(days=offset)
        at = datetime(d.year, d.month, d.day, *hm, tzinfo=KST)
        if WEEKDAYS[d.weekday()] in days and at >= now:
            return at
    return None  # 도달하지 않음


def duplicate_key(body):
    """같은 키면 409 DUPLICATE_TODO (명세 1 "같은 할 일로 보는 기준", B와 같음).
    한 번짜리는 날짜·시각·제목, 반복은 시작일을 빼고 주기·요일(순서 무시)·시각·제목. 둘은 서로 비교하지 않음.
    time과 time_hint는 있는 그대로 비교. mock에는 반복 끝남이 없어서 반복은 늘 끝나지 않은 것으로 봄."""
    repeat = body.get("repeat")
    when = ("once", body.get("date")) if repeat is None else (
        "repeat", repeat["freq"],
        # B는 daily면 weekdays를 저장하지 않음 (parse_repeat)
        () if repeat["freq"] == "daily" else tuple(sorted(set(repeat.get("weekdays") or []), key=WEEKDAYS.index)))
    return body["user_id"], when, body.get("time"), body.get("time_hint"), body["title"].strip()


class Store:
    """메모리 저장소. 같은 request_id는 처음 응답을 그대로 돌려준다."""

    def __init__(self, clock=lambda: datetime.now(KST)):
        self.clock = clock
        self.lock = threading.Lock()
        self.by_request_id = {}
        self.todos = []

    def create(self, body):
        """(HTTP 상태, 응답 본문) 을 돌려준다."""
        with self.lock:
            rid = body.get("request_id") if isinstance(body, dict) else None
            if isinstance(rid, str) and rid in self.by_request_id:
                return 200, self.by_request_id[rid]

            now = self.clock()
            the_date, hm, repeat = validate(body, now)
            title = body["title"].strip()
            for t in self.todos:
                if duplicate_key(t["request"]) == duplicate_key(body):
                    raise ApiError(409, "DUPLICATE_TODO", "같은 할 일이 이미 등록되어 있습니다",
                                   existing_todo_id=t["todo_id"])
            at = next_at(the_date, hm, repeat, now)
            resp = {
                "todo_id": f"t_{len(self.todos) + 1:03d}",
                "title": title,
                "next_at": at.isoformat() if at else None,
                "reminder": at is not None,
            }
            self.by_request_id[rid] = resp
            self.todos.append({**resp, "user_id": body["user_id"], "kind": body["kind"], "request": body,
                               # 반복은 date가 없으면 받은 날부터 (명세 1, DB todos.date = 시작일)
                               "start": the_date or now.date(), "hm": hm})
            return 201, resp

    def list(self, user_id=None):
        with self.lock:
            return [_public(t) for t in self.todos if user_id in (None, t["user_id"])]

    # --- 어르신 앱용 (B 앱 API, 명세 밖) ---

    def today(self):
        return self.clock().date()

    def occurrences(self, user_id, the_date):
        """그날의 회차 목록 (T1). 시각 순, 시각 미정은 맨 뒤."""
        require_user(user_id)
        with self.lock:
            rows = [self._occurrence(t, the_date) for t in self.todos
                    if t["user_id"] == user_id and occurs_on(t, the_date)]
        return sorted(rows, key=lambda r: (r["at"] is None, r["at"] or "", r["todo_id"]))

    def complete(self, todo_id, body):
        """오늘 회차를 끝냄. 같은 request_id나 이미 끝낸 회차면 (200, 처음 결과)."""
        with self.lock:
            if not isinstance(body, dict):
                raise invalid("요청 본문은 JSON 객체여야 합니다")
            rid = body.get("request_id")
            key = ("complete", rid)
            if isinstance(rid, str) and key in self.by_request_id:
                done_user, done_todo, resp = self.by_request_id[key]
                if (done_user, done_todo) != (body.get("user_id"), todo_id):
                    # 다른 사용자·할 일에 쓴 request_id: 처음 결과(남의 끝냄 기록)를 돌려주지 않음 (#85 A 리뷰)
                    raise invalid("request_id가 이미 다른 할 일에 쓰였습니다")
                return 200, resp
            require_uuid(rid)
            todo = self._todo_for(todo_id, body.get("user_id"))
            if body.get("source") not in COMPLETION_SOURCES:
                raise invalid('source는 "tap" 또는 "reminder_button"이어야 합니다')
            the_date = self._today_occurrence(todo, body.get("occurrence_date"))
            done = todo.setdefault("completions", {})
            if the_date in done:  # 같은 회차 두 번 (DB UNIQUE) → 처음 기록 그대로
                status, resp = 200, done[the_date]
            else:
                status = 201
                resp = done[the_date] = {
                    "todo_id": todo["todo_id"],
                    "occurrence_date": the_date.isoformat(),
                    "completed": True,
                    "completed_at": self.clock().replace(microsecond=0).isoformat(),
                    "source": body["source"],
                }
            self.by_request_id[key] = (body["user_id"], todo["todo_id"], resp)
            return status, resp

    def uncomplete(self, todo_id, occurrence_date, user_id):
        """끝냄 되돌리기 (T2 "아직 안 먹었어요"). 오늘 회차만. 기록이 없어도 200 (여러 번 눌러도 같음)."""
        with self.lock:
            todo = self._todo_for(todo_id, user_id)
            the_date = self._today_occurrence(todo, occurrence_date)
            todo.get("completions", {}).pop(the_date, None)
            # 되돌린 회차를 끝냈던 request_id는 잊음. 같은 값으로 다시 보내면 새로 기록 (처음 결과만 돌려주고 기록이 없는 일 막기)
            self.by_request_id = {
                k: v for k, v in self.by_request_id.items()
                if not (k[0] == "complete" and v[1] == todo["todo_id"] and v[2]["occurrence_date"] == the_date.isoformat())
            }
            return 200, {"todo_id": todo["todo_id"], "occurrence_date": the_date.isoformat(),
                         "completed": False, "completed_at": None}

    def _todo_for(self, todo_id, user_id):
        require_user(user_id)
        for t in self.todos:
            if t["todo_id"] == todo_id and t["user_id"] == user_id:
                return t
        # 다른 사람의 할 일도 "없음"으로 (있는지 알려 주지 않음)
        raise ApiError(404, "TODO_NOT_FOUND", "할 일을 찾을 수 없습니다")

    def _today_occurrence(self, todo, value):
        the_date = parse_date(value, "occurrence_date")
        if the_date != self.today():
            # 내일 것을 미리 끝내거나 지난 회차를 고치지 않게 (#77 T1 "내일 화면에는 끝냄 버튼이 없습니다")
            raise bad("INVALID_DATE", "오늘 회차만 끝내거나 되돌릴 수 있습니다")
        if not occurs_on(todo, the_date):
            raise bad("INVALID_DATE", "이 할 일은 그날 회차가 없습니다")
        return the_date

    @staticmethod
    def _occurrence(t, the_date):
        req = t["request"]
        repeat = req.get("repeat")
        done = t.get("completions", {}).get(the_date)
        at = datetime(the_date.year, the_date.month, the_date.day, *t["hm"], tzinfo=KST) if t["hm"] else None
        return {
            "todo_id": t["todo_id"],
            "kind": t["kind"],
            "title": t["title"],
            "occurrence_date": the_date.isoformat(),
            # 할 일 칸 이름은 명세 1과 같게 (DB의 repeat_freq·repeat_weekdays는 쓰지 않음)
            "time": req.get("time"),
            "time_hint": req.get("time_hint"),
            "repeat": {"freq": repeat["freq"], "weekdays": repeat.get("weekdays")} if repeat else None,
            # 그 회차의 시각. time_hint는 기본 시각으로 바꾼 값. 시각 미정이면 null
            "at": at.isoformat() if at else None,
            "completed": done is not None,
            "completed_at": done["completed_at"] if done else None,
        }


def _public(t):
    """GET /todos (확인용) 응답. 내부 계산용 칸은 뺀다."""
    return {k: v for k, v in t.items() if k not in {"start", "hm", "completions"}}


def occurs_on(t, the_date):
    """그날 회차가 있는지. 한 번짜리는 그날만, 반복은 시작일부터 (매주는 그 요일만)."""
    repeat = t["request"].get("repeat")
    if repeat is None:
        return the_date == t["start"]
    if the_date < t["start"]:
        return False
    return repeat["freq"] == "daily" or WEEKDAYS[the_date.weekday()] in repeat["weekdays"]


COMPLETIONS_PATH = re.compile(r"/senior/todos/([^/]+)/completions(?:/([^/]+))?")


def make_handler(store):
    class Handler(MockHandler):
        log_name = "todo-mock"
        allowed_methods = ("GET", "POST", "DELETE")

        def route(self, method, path, query, body):
            def q(name):
                return query.get(name, [None])[0]

            if path == "/senior/todos" and method == "GET":
                value = q("date")
                the_date = parse_date(value, "date") if value is not None else store.today()
                return 200, {"date": the_date.isoformat(), "todos": store.occurrences(q("user_id"), the_date)}
            m = COMPLETIONS_PATH.fullmatch(path)
            if m and method == "POST" and m[2] is None:
                return store.complete(m[1], body)
            if m and method == "DELETE" and m[2] is not None:
                return store.uncomplete(m[1], m[2], q("user_id"))
            if path != "/todos":
                return super().route(method, path, query, body)
            if method == "POST":
                return store.create(body)
            if method == "GET":
                user_id = query.get("user_id", [None])[0]
                return 200, {"todos": store.list(user_id)}
            return super().route(method, path, query, body)

    return Handler


def main():
    run(make_handler(Store()), "할 일 등록 API mock (명세 1)", 8045, "할 일 mock")


if __name__ == "__main__":
    main()
