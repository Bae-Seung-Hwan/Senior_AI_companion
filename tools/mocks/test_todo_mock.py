"""할 일 등록 mock 테스트.  실행: python -m unittest discover tools/mocks"""

import json
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime
from http.server import ThreadingHTTPServer

from todo_mock import KST, ApiError, Store, make_handler

# 테스트 기준 시각: 2026-11-23(월) 10:00 KST
NOW = datetime(2026, 11, 23, 10, 0, tzinfo=KST)


def req(**over):
    body = {
        "request_id": str(uuid.uuid4()),
        "user_id": "u_123",
        "kind": "appointment",
        "title": "치과 예약",
        "date": "2026-11-24",
        "time": "15:30",
        "time_hint": None,
        "repeat": None,
        "original_text": "내일 오후 세 시 반에 치과 예약 있어요",
        "source": {"conversation_id": "c_456", "message_id": "m_789"},
    }
    body.update(over)
    return body


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def create(self, **over):
        return self.store.create(req(**over))

    def error_code(self, **over):
        with self.assertRaises(ApiError) as ctx:
            self.create(**over)
        return ctx.exception.status, ctx.exception.code

    def test_정상_등록(self):
        status, resp = self.create()
        self.assertEqual(status, 201)
        self.assertEqual(resp, {"todo_id": "t_001", "title": "치과 예약",
                                "next_at": "2026-11-24T15:30:00+09:00", "reminder": True})

    def test_같은_request_id는_처음_응답_그대로(self):
        body = req()
        first = self.store.create(body)
        again = self.store.create({**body, "title": "바뀐 제목"})
        self.assertEqual(first[0], 201)
        self.assertEqual(again, (200, first[1]))
        self.assertEqual(len(self.store.list()), 1)

    def test_time_hint는_기본_시각으로(self):
        _, resp = self.create(time=None, time_hint="morning")
        self.assertEqual(resp["next_at"], "2026-11-24T08:00:00+09:00")

    def test_시각_미정이면_알림_없음(self):
        _, resp = self.create(time=None)
        self.assertEqual((resp["next_at"], resp["reminder"]), (None, False))

    def test_매일_복약은_오늘부터_다음_시각(self):
        # 오늘 08:00은 지났으니 내일 08:00
        _, resp = self.create(kind="medication", title="혈압약", date=None, time=None,
                              time_hint="morning", repeat={"freq": "daily"})
        self.assertEqual(resp["next_at"], "2026-11-24T08:00:00+09:00")
        _, resp = self.create(date=None, time="21:00", repeat={"freq": "daily"})
        self.assertEqual(resp["next_at"], "2026-11-23T21:00:00+09:00")

    def test_매주_반복은_다음_해당_요일(self):
        _, resp = self.create(date=None, time="09:00", repeat={"freq": "weekly", "weekdays": ["THU"]})
        self.assertEqual(resp["next_at"], "2026-11-26T09:00:00+09:00")

    def test_오류_코드(self):
        self.assertEqual(self.error_code(date="2026-11-22"), (400, "INVALID_DATE"))
        self.assertEqual(self.error_code(date="2026-11-23", time="09:00"), (400, "INVALID_DATE"))
        self.assertEqual(self.error_code(title="  "), (400, "MISSING_TITLE"))
        self.assertEqual(self.error_code(date=None), (400, "MISSING_SCHEDULE"))
        self.assertEqual(self.error_code(user_id="u_unknown"), (404, "USER_NOT_FOUND"))
        self.assertEqual(self.error_code(kind="party"), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(time="3시"), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(request_id="abc"), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(repeat={"freq": "weekly"}), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(time_hint="morning"), (400, "INVALID_REQUEST"))  # time과 둘 다

    def test_같은_할_일은_409(self):
        _, first = self.create()
        with self.assertRaises(ApiError) as ctx:
            self.create(title=" 치과 예약 ")  # request_id만 다름
        err = ctx.exception
        self.assertEqual((err.status, err.code), (409, "DUPLICATE_TODO"))
        self.assertEqual(err.extra, {"existing_todo_id": first["todo_id"]})
        self.assertEqual(len(self.store.list()), 1)

    def test_중복_판단은_사용자_날짜_시각_제목(self):
        self.create()
        for over in ({"user_id": "u_456"}, {"date": "2026-11-25"}, {"time": "16:00"},
                     {"title": "안과 예약"}, {"time": None, "time_hint": "evening"}):
            self.assertEqual(self.create(**over)[0], 201, over)

    def test_time이_없으면_time_hint로_중복_판단(self):
        self.create(time=None, time_hint="morning")
        self.assertEqual(self.error_code(time=None, time_hint="morning"), (409, "DUPLICATE_TODO"))
        self.assertEqual(self.create(time=None, time_hint="noon")[0], 201)

    def test_반복은_시작일을_보지_않고_요일_순서도_무시(self):
        pill = {"kind": "medication", "title": "혈압약", "time": None, "time_hint": "morning"}
        self.create(**pill, date=None, repeat={"freq": "weekly", "weekdays": ["MON", "THU"]})
        dup = {**pill, "date": "2026-12-20", "repeat": {"freq": "weekly", "weekdays": ["THU", "MON"]}}
        self.assertEqual(self.error_code(**dup), (409, "DUPLICATE_TODO"))
        self.assertEqual(self.create(**pill, date=None, repeat={"freq": "daily"})[0], 201)  # 주기가 다름

    def test_매일_반복은_요일을_보지_않음(self):
        # B는 daily면 weekdays를 저장하지 않아서 409 (#107 A 리뷰)
        self.create(date=None, repeat={"freq": "daily"})
        self.assertEqual(self.error_code(date=None, repeat={"freq": "daily", "weekdays": ["MON"]}),
                         (409, "DUPLICATE_TODO"))

    def test_한_번짜리와_반복은_서로_비교하지_않음(self):
        self.create(date="2026-12-20", repeat={"freq": "daily"})
        self.assertEqual(self.create(date="2026-12-20")[0], 201)

    def test_중복이어도_같은_request_id면_200(self):
        body = req()
        _, first = self.store.create(body)
        self.assertEqual(self.store.create(body), (200, first))

    def test_잘못된_시각_형식(self):
        for value in ("+5:30", " 5:30", "5:30", "05:3", "١٢:٣٠", "24:00", 1530):
            self.assertEqual(self.error_code(time=value), (400, "INVALID_REQUEST"), value)

    def test_오류는_저장하지_않음(self):
        body = req(title="")
        with self.assertRaises(ApiError):
            self.store.create(body)
        status, _ = self.store.create({**body, "title": "치과"})
        self.assertEqual(status, 201)


class SeniorTodosTest(unittest.TestCase):
    """어르신 앱용 회차 목록·끝냄 (B 앱 API, #46)"""

    def setUp(self):
        self.now = NOW
        self.store = Store(clock=lambda: self.now)

    def add(self, **over):
        return self.store.create(req(**over))[1]["todo_id"]

    def done(self, todo_id, **over):
        body = {"request_id": str(uuid.uuid4()), "user_id": "u_123",
                "occurrence_date": "2026-11-23", "source": "tap", **over}
        return self.store.complete(todo_id, body)

    def day(self, the_date):
        return self.store.occurrences("u_123", date.fromisoformat(the_date))

    def error_code(self, fn, *args, **kwargs):
        with self.assertRaises(ApiError) as ctx:
            fn(*args, **kwargs)
        return ctx.exception.status, ctx.exception.code

    def test_회차_목록_칸(self):
        tid = self.add(kind="medication", title="혈압약", date=None, time=None,
                       time_hint="morning", repeat={"freq": "daily"})
        self.assertEqual(self.day("2026-11-23"), [{
            "todo_id": tid, "kind": "medication", "title": "혈압약", "occurrence_date": "2026-11-23",
            "time": None, "time_hint": "morning", "repeat": {"freq": "daily", "weekdays": None},
            "at": "2026-11-23T08:00:00+09:00", "completed": False, "completed_at": None,
        }])

    def test_그날_회차만_시각_순_시각_미정은_뒤(self):
        self.add(title="치과", date="2026-11-23", time="15:30")
        self.add(title="관리비 내기", kind="task", date="2026-11-23", time=None)
        self.add(title="혈압약", date=None, time=None, time_hint="bedtime", repeat={"freq": "daily"})
        self.add(title="수영", date=None, time="09:00", repeat={"freq": "weekly", "weekdays": ["THU"]})
        self.add(title="안과", date="2026-11-24", time="11:00")
        self.assertEqual([t["title"] for t in self.day("2026-11-23")], ["치과", "혈압약", "관리비 내기"])
        self.assertEqual([t["title"] for t in self.day("2026-11-24")], ["안과", "혈압약"])
        self.assertEqual([t["title"] for t in self.day("2026-11-26")], ["수영", "혈압약"])  # 목요일
        self.assertEqual(self.day("2026-11-22"), [])  # 반복은 등록한 날부터

    def test_오늘_오후에_등록한_매일_아침_약도_오늘_목록에(self):
        # 10시에 "매일 아침(08:00)"을 등록 → 알림은 내일부터지만 오늘 회차는 보임 (#77 T1 규칙)
        tid = self.add(date=None, time=None, time_hint="morning", repeat={"freq": "daily"})
        self.assertEqual([t["todo_id"] for t in self.day("2026-11-23")], [tid])

    def test_끝냄_기록과_목록(self):
        tid = self.add(date=None, time="21:00", repeat={"freq": "daily"})
        self.now = NOW.replace(hour=8, minute=5, second=7, microsecond=123)
        status, resp = self.done(tid)
        self.assertEqual(status, 201)
        self.assertEqual(resp, {"todo_id": tid, "occurrence_date": "2026-11-23", "completed": True,
                                "completed_at": "2026-11-23T08:05:07+09:00", "source": "tap"})
        row = self.day("2026-11-23")[0]
        self.assertEqual((row["completed"], row["completed_at"]), (True, "2026-11-23T08:05:07+09:00"))
        self.assertFalse(self.day("2026-11-24")[0]["completed"])  # 회차마다 따로

    def test_같은_회차_두_번이면_처음_결과(self):
        tid = self.add(title="혈압약", date="2026-11-23", time="21:00")
        _, first = self.done(tid)
        self.now = NOW.replace(hour=11)
        self.assertEqual(self.done(tid, source="reminder_button"), (200, first))

    def test_같은_request_id는_처음_응답_그대로(self):
        tid = self.add(date="2026-11-23", time="21:00")
        body = {"request_id": str(uuid.uuid4()), "user_id": "u_123", "occurrence_date": "2026-11-23", "source": "tap"}
        first = self.store.complete(tid, body)
        self.assertEqual(first[0], 201)
        self.assertEqual(self.store.complete(tid, {**body, "source": "reminder_button"}), (200, first[1]))

    def test_같은_request_id를_다른_할_일이나_사람에게_쓰면_400(self):
        tid = self.add(title="혈압약", date="2026-11-23", time="21:00")
        other = self.add(title="치과", date="2026-11-23", time="15:00")
        rid = str(uuid.uuid4())
        self.assertEqual(self.done(tid, request_id=rid)[0], 201)
        self.assertEqual(self.error_code(self.done, other, request_id=rid), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(self.done, tid, request_id=rid, user_id="u_456"), (400, "INVALID_REQUEST"))
        self.assertFalse(self.day("2026-11-23")[0]["completed"])  # 치과(15:00)는 끝나지 않음

    def test_되돌린_뒤_같은_request_id로_다시_보내면_새로_기록(self):
        tid = self.add(date="2026-11-23", time="21:00")
        rid = str(uuid.uuid4())
        self.done(tid, request_id=rid)
        self.store.uncomplete(tid, "2026-11-23", "u_123")
        status, resp = self.done(tid, request_id=rid)
        self.assertEqual((status, resp["completed"]), (201, True))
        self.assertTrue(self.day("2026-11-23")[0]["completed"])

    def test_되돌리기(self):
        tid = self.add(date="2026-11-23", time="21:00")
        self.done(tid)
        status, resp = self.store.uncomplete(tid, "2026-11-23", "u_123")
        self.assertEqual(status, 200)
        self.assertEqual(resp, {"todo_id": tid, "occurrence_date": "2026-11-23",
                                "completed": False, "completed_at": None})
        self.assertFalse(self.day("2026-11-23")[0]["completed"])
        self.assertEqual(self.store.uncomplete(tid, "2026-11-23", "u_123")[0], 200)  # 다시 눌러도 같음
        self.assertEqual(self.done(tid)[0], 201)  # 새로 끝낼 수 있음

    def test_끝냄_오류(self):
        tid = self.add(date=None, time="21:00", repeat={"freq": "weekly", "weekdays": ["MON", "WED"]})
        self.assertEqual(self.error_code(self.done, tid, occurrence_date="2026-11-24"), (400, "INVALID_DATE"))
        self.assertEqual(self.error_code(self.done, tid, occurrence_date="2026-11-22"), (400, "INVALID_DATE"))
        self.assertEqual(self.error_code(self.done, tid, occurrence_date="11월 23일"), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(self.done, tid, source="voice"), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(self.done, tid, request_id="abc"), (400, "INVALID_REQUEST"))
        self.assertEqual(self.error_code(self.done, "t_999"), (404, "TODO_NOT_FOUND"))
        self.assertEqual(self.error_code(self.done, tid, user_id="u_456"), (404, "TODO_NOT_FOUND"))
        self.assertEqual(self.error_code(self.done, tid, user_id="u_unknown"), (404, "USER_NOT_FOUND"))
        self.assertEqual(self.error_code(self.store.uncomplete, tid, "2026-11-24", "u_123"), (400, "INVALID_DATE"))
        self.assertEqual(self.error_code(self.store.occurrences, "u_unknown", NOW.date()), (404, "USER_NOT_FOUND"))

    def test_그날_회차가_없으면_끝낼_수_없음(self):
        self.now = NOW.replace(day=24)  # 화요일
        tid = self.add(date=None, time="21:00", repeat={"freq": "weekly", "weekdays": ["MON"]})
        self.assertEqual(self.error_code(self.done, tid, occurrence_date="2026-11-24"), (400, "INVALID_DATE"))

    def test_확인용_목록에는_계산용_칸이_없음(self):
        tid = self.add(date="2026-11-23", time="21:00")
        self.done(tid)
        self.assertEqual(set(self.store.list()[0]), {"todo_id", "title", "next_at", "reminder",
                                                     "user_id", "kind", "request"})


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Store(clock=lambda: NOW)))
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def call(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_등록_후_목록에_보임(self):
        status, resp = self.call("POST", "/todos", req(user_id="u_http"))
        self.assertEqual(status, 201)
        _, listed = self.call("GET", "/todos?user_id=u_http")
        self.assertEqual([t["todo_id"] for t in listed["todos"]], [resp["todo_id"]])

    def test_오류_형식(self):
        status, resp = self.call("POST", "/todos", req(date="2026-01-01"))
        self.assertEqual(status, 400)
        self.assertEqual(resp["error"]["code"], "INVALID_DATE")
        self.assertIn("message", resp["error"])

    def test_중복_오류_본문(self):
        _, first = self.call("POST", "/todos", req(user_id="u_dup"))
        status, resp = self.call("POST", "/todos", req(user_id="u_dup"))
        self.assertEqual(status, 409)
        self.assertEqual(resp["error"]["code"], "DUPLICATE_TODO")
        self.assertEqual(resp["error"]["existing_todo_id"], first["todo_id"])
        self.assertIn("message", resp["error"])

    def test_가짜_장애_헤더(self):
        status, resp = self.call("POST", "/todos", req(), headers={"X-Mock-Fail": "503"})
        self.assertEqual((status, resp["error"]["code"]), (503, "MOCK_FAILURE"))

    def test_잘못된_지연_헤더는_무시(self):
        for value in ("abc", "-1"):
            status, _ = self.call("POST", "/todos", req(title=f"지연 {value}"), headers={"X-Mock-Delay": value})
            self.assertEqual(status, 201)

    def test_회차_목록_끝냄_되돌리기(self):
        _, made = self.call("POST", "/todos", req(user_id="u_app", date="2026-11-23", time="21:00",
                                                  kind="medication", title="혈압약"))
        tid = made["todo_id"]
        status, day = self.call("GET", "/senior/todos?user_id=u_app")  # date 없으면 오늘
        self.assertEqual(status, 200)
        self.assertEqual(day["date"], "2026-11-23")
        self.assertEqual([(t["todo_id"], t["completed"]) for t in day["todos"]], [(tid, False)])

        body = {"request_id": str(uuid.uuid4()), "user_id": "u_app", "occurrence_date": "2026-11-23", "source": "tap"}
        status, resp = self.call("POST", f"/senior/todos/{tid}/completions", body)
        self.assertEqual((status, resp["completed"]), (201, True))
        self.assertEqual(self.call("POST", f"/senior/todos/{tid}/completions", body), (200, resp))
        _, day = self.call("GET", "/senior/todos?user_id=u_app&date=2026-11-23")
        self.assertEqual(day["todos"][0]["completed_at"], resp["completed_at"])

        status, resp = self.call("DELETE", f"/senior/todos/{tid}/completions/2026-11-23?user_id=u_app")
        self.assertEqual((status, resp["completed"]), (200, False))
        _, day = self.call("GET", "/senior/todos?user_id=u_app")
        self.assertFalse(day["todos"][0]["completed"])

    def test_회차_목록_오류(self):
        status, resp = self.call("GET", "/senior/todos?user_id=u_app&date=tomorrow")
        self.assertEqual((status, resp["error"]["code"]), (400, "INVALID_REQUEST"))
        status, resp = self.call("POST", "/senior/todos/t_999/completions",
                                 {"request_id": str(uuid.uuid4()), "user_id": "u_app",
                                  "occurrence_date": "2026-11-23", "source": "tap"})
        self.assertEqual((status, resp["error"]["code"]), (404, "TODO_NOT_FOUND"))

    def test_DELETE_preflight_허용(self):
        r = urllib.request.Request(self.base + "/senior/todos/t_001/completions/2026-11-23", method="OPTIONS")
        with urllib.request.urlopen(r) as resp:
            self.assertIn("DELETE", resp.headers["Access-Control-Allow-Methods"])

    def test_JSON_아님(self):
        r = urllib.request.Request(self.base + "/todos", data=b"{", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(r)
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
