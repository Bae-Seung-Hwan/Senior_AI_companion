"""하루 요약 mock 테스트.  실행: python -m unittest discover tools/mocks"""

import contextlib
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer

from report_mock import KST, ApiError, Store, make_handler

NOW = datetime(2026, 11, 22, 21, 0, 5, tzinfo=KST)
HEALTH = "무릎이 조금 쑤신다고 하셔서 집에서 쉬셨어요."

PUSH = {"guardian_id": "u_789", "channel": "push", "kind": "report", "priority": "normal"}
PUSH_QUEUED = {**PUSH, "status": "queued", "scheduled_at": None}
PUSH_SENT = {**PUSH, "status": "sent", "scheduled_at": None}


def req(**over):
    body = {
        "request_id": str(uuid.uuid4()),
        "user_id": "u_123",
        "date": "2026-11-22",
        "brief": "AI와 여섯 번 이야기를 나누셨어요.",
        "sections": {
            "schedule": "오후에 치과에 다녀오셨고, 혈압약도 잘 챙겨 드셨어요.",
            "health": HEALTH,
            "mood": "손주 시험 이야기를 하시며 즐거워하셨어요.",
        },
        "mood_level": "good",
        "stats": {"conversation_count": 6, "completed_todos": 2},
        "generated_at": "2026-11-22T21:00:00+09:00",
    }
    body.update(over)
    return body


def error_code(fn, *args):
    try:
        fn(*args)
    except ApiError as e:
        return e.status, e.code
    raise AssertionError("ApiError가 나지 않음")


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def submit(self, **over):
        return self.store.submit(req(**over))

    def error_code(self, **over):
        with self.assertRaises(ApiError) as ctx:
            self.submit(**over)
        return ctx.exception.status, ctx.exception.code

    def test_기본은_아무것도_공유하지_않음(self):
        status, resp = self.submit()
        self.assertEqual(status, 202)
        self.assertEqual(resp, {"report_id": "r_001", "shared_sections": [], "deliveries": [PUSH_QUEUED]})
        view = self.store.list()[0]["guardian_view"]
        self.assertEqual(view["brief"], "AI와 여섯 번 이야기를 나누셨어요.")
        self.assertEqual(view["sections"], {})
        self.assertNotIn("mood_level", view)

    def test_모두_공유하는_사용자(self):
        _, resp = self.submit(user_id="u_share_all")
        self.assertEqual(resp["shared_sections"], ["schedule", "health", "mood"])
        view = self.store.list()[0]["guardian_view"]
        self.assertEqual(view["sections"]["health"], HEALTH)
        self.assertEqual(view["mood_level"], "good")

    def test_켠_항목만_전달(self):
        self.store.set_scope("u_123", {"schedule": True, "mood": True})
        _, resp = self.submit()
        self.assertEqual(resp["shared_sections"], ["schedule", "mood"])
        view = self.store.list()[0]["guardian_view"]
        self.assertEqual(set(view["sections"]), {"schedule", "mood"})
        self.assertEqual(view["mood_level"], "good")

    def test_기분을_안_켜면_mood_level도_안_보임(self):
        self.store.set_scope("u_123", {"schedule": True})
        self.submit()
        self.assertNotIn("mood_level", self.store.list()[0]["guardian_view"])

    def test_공유_목록은_동의만_보고_내용은_보지_않음(self):
        # 일정 동의면 completed_todos, 기분 동의면 mood_level이 가서 section이 비어도 공유한 것 (#110 A 리뷰)
        _, resp = self.submit(user_id="u_share_all", sections={"schedule": None, "health": HEALTH})
        self.assertEqual(resp["shared_sections"], ["schedule", "health", "mood"])

    def test_늦게_도착한_옛_요약은_덮어쓰지_않음(self):
        _, new = self.submit(brief="21:05 판", generated_at="2026-11-22T21:05:00+09:00")
        old = req(brief="21:00 판", generated_at="2026-11-22T21:00:00+09:00")
        self.assertEqual(self.store.submit(old), (202, new))
        self.assertEqual(self.store.list()[0]["brief"], "21:05 판")
        self.assertEqual(self.store.submit(old), (202, new))  # 옛 판 request_id도 기억

    def test_푸시_본문에는_brief만(self):
        self.submit(user_id="u_share_all")
        saved = self.store.list()[0]
        self.assertEqual(saved["push_body"], "AI와 여섯 번 이야기를 나누셨어요.")
        self.assertNotIn(HEALTH, saved["push_body"])

    def test_보호자_없으면_빈_deliveries(self):
        status, resp = self.submit(user_id="u_no_guardian")
        self.assertEqual((status, resp["deliveries"]), (202, []))

    def test_보내기_전에는_같은_날짜를_덮어씀(self):
        _, first = self.submit()
        _, second = self.submit(brief="오늘은 조용히 쉬셨어요.")
        self.assertEqual(first["report_id"], second["report_id"])
        reports = self.store.list()
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["brief"], "오늘은 조용히 쉬셨어요.")

    def test_다른_날짜는_새_요약(self):
        _, first = self.submit()
        _, second = self.submit(date="2026-11-23")
        self.assertNotEqual(first["report_id"], second["report_id"])

    def test_같은_request_id는_새로_처리하지_않음(self):
        body = req()
        first = self.store.submit(body)
        again = self.store.submit({**body, "brief": "바뀐 요약"})
        self.assertEqual(again, first)
        self.assertEqual(self.store.list()[0]["brief"], "AI와 여섯 번 이야기를 나누셨어요.")

    def test_덮어쓴_뒤에도_이전_request_id를_기억(self):
        old = req()
        self.store.submit(old)
        self.submit(brief="새 요약")  # 다른 request_id로 덮어씀
        status, resp = self.store.submit({**old, "brief": "예전 요약 재시도"})
        self.assertEqual(status, 202)
        self.assertEqual(self.store.list()[0]["brief"], "새 요약")  # 예전 재시도가 덮어쓰지 않음
        self.assertEqual(len(self.store.list()[0]["request_ids"]), 2)
        self.assertEqual(resp["report_id"], "r_001")

    def test_보낸_뒤에는_409_ALREADY_SENT(self):
        old = req()
        _, first = self.store.submit(old)
        status, sent = self.store.send(first["report_id"])
        self.assertEqual((status, sent["deliveries"]), (200, [PUSH_SENT]))
        self.assertEqual(self.error_code(brief="늦게 온 요약"), (409, "ALREADY_SENT"))
        # 보낸 뒤에도 원래 request_id 재시도는 저장된 결과를 돌려줌 (409 아님)
        status, resp = self.store.submit(old)
        self.assertEqual((status, resp["deliveries"]), (202, [PUSH_SENT]))

    def test_공유_범위를_바꿔도_이미_받은_요약의_목록은_그대로(self):
        self.submit()
        self.store.set_scope("u_123", {"health": True})
        saved = self.store.list()[0]
        self.assertEqual(saved["shared_sections"], [])
        # 아직 안 보낸 요약이라 보호자 화면은 지금 동의 기준
        self.assertEqual(set(saved["guardian_view"]["sections"]), {"health"})

    def test_무료_등급은_주_1회_scheduled(self):
        status, resp = self.submit(user_id="u_free_weekly")  # 2026-11-22 (일)
        self.assertEqual(status, 202)
        self.assertEqual(resp["deliveries"], [{**PUSH, "status": "scheduled", "scheduled_at": "2026-11-29T21:00:00+09:00"}])
        _, sent = self.store.send(resp["report_id"])
        self.assertEqual(sent["deliveries"], [PUSH_SENT])

    def test_묶음_발송_시각은_다음_날부터_첫_일요일_21시(self):
        cases = {
            "2026-11-23": "2026-11-29T21:00:00+09:00",  # 월
            "2026-11-28": "2026-11-29T21:00:00+09:00",  # 토
            "2026-11-29": "2026-12-06T21:00:00+09:00",  # 일 → 다음 주 일요일
        }
        for day, expected in cases.items():
            with self.subTest(day=day):
                _, resp = self.submit(user_id="u_free_weekly", date=day)
                self.assertEqual(resp["deliveries"][0]["scheduled_at"], expected)

    def test_유료_등급은_scheduled_at_없음(self):
        _, resp = self.submit()
        self.assertEqual((resp["deliveries"][0]["status"], resp["deliveries"][0]["scheduled_at"]), ("queued", None))

    def test_대화_횟수는_항상_완료한_할_일은_일정_공유일_때만(self):
        self.submit()
        self.assertEqual(self.store.list()[0]["guardian_view"]["stats"], {"conversation_count": 6})
        self.store.set_scope("u_123", {"schedule": True})
        self.assertEqual(self.store.list()[0]["guardian_view"]["stats"], {"conversation_count": 6, "completed_todos": 2})
        self.assertEqual(self.store.list()[0]["push_body"], "AI와 여섯 번 이야기를 나누셨어요.")  # 푸시 본문에는 brief만

    def test_stats가_없으면_빈_stats(self):
        self.submit(user_id="u_share_all", stats=None)
        self.assertEqual(self.store.list()[0]["guardian_view"]["stats"], {})

    def test_보낸_뒤_새로_켠_항목은_소급하지_않음(self):
        self.store.set_scope("u_123", {"mood": True})
        _, resp = self.submit()
        self.store.send(resp["report_id"])
        self.store.set_scope("u_123", {"schedule": True, "health": True})
        view = self.store.list()[0]["guardian_view"]
        self.assertEqual(set(view["sections"]), {"mood"})
        self.assertNotIn("completed_todos", view["stats"])  # 일정 공유도 보낸 뒤에 켰으니 소급 안 함
        self.assertEqual(self.store.list()[0]["sent_scope"], {"schedule": False, "health": False, "mood": True})

    def test_철회는_보낸_요약에도_바로_반영(self):
        _, resp = self.submit(user_id="u_share_all")
        self.store.send(resp["report_id"])
        self.store.set_scope("u_share_all", {"schedule": False, "mood": False})
        view = self.store.list()[0]["guardian_view"]
        self.assertEqual(set(view["sections"]), {"health"})
        self.assertNotIn("mood_level", view)
        self.assertEqual(view["stats"], {"conversation_count": 6})
        # 다시 켜면 보낸 시점에 동의했던 항목이라 다시 보임
        self.store.set_scope("u_share_all", {"schedule": True})
        self.assertEqual(set(self.store.list()[0]["guardian_view"]["sections"]), {"schedule", "health"})

    def test_오류_코드(self):
        self.assertEqual(self.error_code(user_id="u_unknown"), (404, "USER_NOT_FOUND"))
        bad_cases = [
            {"request_id": "abc"},
            {"user_id": ""},
            {"date": "11월 22일"},
            {"date": "20261122"},  # fromisoformat은 받음
            {"brief": " "},
            {"sections": "일정"},
            {"sections": {"health": 3}},
            {"mood_level": "great"},
            {"mood_level": None},
            {"stats": []},
            {"generated_at": "2026-11-22T21:00:00"},  # 시간대 없음
        ]
        for over in bad_cases:
            with self.subTest(over=over):
                self.assertEqual(self.error_code(**over), (400, "INVALID_REQUEST"))

    def test_mock_전용_오류(self):
        with self.assertRaises(ApiError) as ctx:
            self.store.send("r_999")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")
        with self.assertRaises(ApiError) as ctx:
            self.store.set_scope("u_123", {"location": True})
        self.assertEqual(ctx.exception.code, "INVALID_REQUEST")

    def test_오류는_저장하지_않음(self):
        body = req(mood_level="great")
        with self.assertRaises(ApiError):
            self.store.submit(body)
        status, _ = self.store.submit({**body, "mood_level": "good"})
        self.assertEqual(status, 202)


class GuardianApiTest(unittest.TestCase):
    """보호자 앱 G2·G3 (실제 B guardian_reports.py와 같은 모양, #51)."""

    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def make(self, **over):
        _, resp = self.store.submit(req(**over))
        return resp["report_id"]

    def test_받은_요약만_최근_날짜부터(self):
        old = self.make(date="2026-11-20")
        new = self.make(date="2026-11-21")
        self.make(date="2026-11-22")  # 아직 안 보냄 → 안 보임
        self.store.send(old)
        self.store.send(new)
        _, body = self.store.guardian_list("u_789", "u_123")
        self.assertEqual([(r["report_id"], r["date"], r["opened_at"]) for r in body["reports"]],
                         [(new, "2026-11-21", None), (old, "2026-11-20", None)])
        self.assertEqual(set(body["reports"][0]), {"report_id", "date", "brief", "opened_at"})

    def test_상세는_공유한_항목만_B와_같은_모양(self):
        rid = self.make()
        self.store.set_scope("u_123", {"mood": True})
        self.store.send(rid)
        _, d = self.store.guardian_detail("u_789", rid)
        self.assertEqual(d, {"report_id": rid, "senior_id": "u_123", "senior_name": "김영자 님",
                             "date": "2026-11-22", "brief": "AI와 여섯 번 이야기를 나누셨어요.",
                             "sections": {"mood": req()["sections"]["mood"]}, "stats": {"conversation_count": 6},
                             "mood_level": "good", "opened_at": None})

    def test_열어_보면_처음_시각만(self):
        rid = self.make()
        self.store.send(rid)
        self.assertEqual(self.store.guardian_opened("u_789", rid), (200, {"report_id": rid, "opened_at": NOW.isoformat()}))
        self.store.clock = lambda: NOW + timedelta(hours=1)
        self.assertEqual(self.store.guardian_opened("u_789", rid)[1]["opened_at"], NOW.isoformat())
        self.assertEqual(self.store.guardian_detail("u_789", rid)[1]["opened_at"], NOW.isoformat())

    def test_오류(self):
        unsent = self.make()
        self.assertEqual(error_code(self.store.guardian_detail, "u_789", unsent), (404, "NOT_FOUND"))
        self.assertEqual(error_code(self.store.guardian_opened, "u_789", "r_999"), (404, "NOT_FOUND"))
        self.assertEqual(error_code(self.store.guardian_list, "u_123", "u_123"), (403, "NOT_GUARDIAN"))
        self.assertEqual(error_code(self.store.guardian_detail, None, unsent), (400, "INVALID_REQUEST"))


class SeniorApiTest(unittest.TestCase):
    """어르신 앱 R1·R2 (#30 구성안 "B 서버에 필요한 것", B 앱 API 가칭)."""

    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def make(self, **over):
        _, resp = self.store.submit(req(**over))
        return resp["report_id"]

    def test_목록은_보내기_전_것도_내_것만_최근_날짜부터(self):
        old = self.make(date="2026-11-20")
        new = self.make(date="2026-11-22")  # 아직 안 보냄 → 어르신은 봄
        self.store.send(old)
        self.make(user_id="u_other")
        _, body = self.store.senior_list("u_123")
        self.assertEqual([(r["report_id"], r["date"]) for r in body["reports"]],
                         [(new, "2026-11-22"), (old, "2026-11-20")])
        self.assertEqual(set(body["reports"][0]), {"report_id", "date", "brief"})

    def test_상세는_모든_칸과_칸마다_공유_표시(self):
        rid = self.make()
        self.store.set_scope("u_123", {"schedule": True, "mood": True})
        _, d = self.store.senior_detail("u_123", rid)
        self.assertEqual(d, {"report_id": rid, "date": "2026-11-22", "brief": "AI와 여섯 번 이야기를 나누셨어요.",
                             "sections": req()["sections"], "completed_todos": 2,
                             "shared": {"schedule": "pending", "health": "private", "mood": "pending"},
                             "guardian_label": "따님"})
        self.assertNotIn("mood_level", d)
        self.store.send(rid)
        self.assertEqual(self.store.senior_detail("u_123", rid)[1]["shared"],
                         {"schedule": "delivered", "health": "private", "mood": "delivered"})

    def test_공유_표시는_보호자_화면과_같은_범위(self):
        rid = self.make()
        self.store.set_scope("u_123", {"mood": True})
        self.store.send(rid)
        self.store.set_scope("u_123", {"schedule": True, "mood": False})  # 보낸 뒤 켠 것은 소급 안 함, 끈 것은 바로
        _, d = self.store.senior_detail("u_123", rid)
        self.assertEqual(d["shared"], {"schedule": "private", "health": "private", "mood": "private"})
        self.assertEqual(self.store.guardian_detail("u_789", rid)[1]["sections"], {})

    def test_보호자가_없으면_공유_표시_없음(self):
        rid = self.make(user_id="u_no_guardian", sections={"schedule": "산책하셨어요.", "health": None})
        _, d = self.store.senior_detail("u_no_guardian", rid)
        self.assertEqual((d["sections"], d["shared"], d["guardian_label"]), ({"schedule": "산책하셨어요."}, None, None))

    def test_오류(self):
        rid = self.make()
        self.assertEqual(error_code(self.store.senior_detail, "u_other", rid), (404, "NOT_FOUND"))
        self.assertEqual(error_code(self.store.senior_detail, "u_123", "r_999"), (404, "NOT_FOUND"))
        self.assertEqual(error_code(self.store.senior_list, "u_789"), (403, "NOT_SENIOR"))
        self.assertEqual(error_code(self.store.senior_list, None), (400, "INVALID_REQUEST"))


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

    def test_첫_시연_흐름(self):
        # 어르신이 일정 공유를 켬 → A가 요약을 보냄 → 발송 → 보호자 화면에는 일정만
        status, _ = self.call("PUT", "/mock/share-scope/u_demo", {"schedule": True})
        self.assertEqual(status, 200)
        status, resp = self.call("POST", "/guardian-reports/daily", req(user_id="u_demo"))
        self.assertEqual((status, resp["shared_sections"]), (202, ["schedule"]))
        status, _ = self.call("POST", f"/mock/guardian-reports/{resp['report_id']}/send", {})
        self.assertEqual(status, 200)
        _, listed = self.call("GET", "/guardian-reports?user_id=u_demo")
        view = listed["reports"][0]["guardian_view"]
        self.assertEqual(set(view["sections"]), {"schedule"})
        status, resp = self.call("POST", "/guardian-reports/daily", req(user_id="u_demo"))
        self.assertEqual((status, resp["error"]["code"]), (409, "ALREADY_SENT"))

    def test_보호자_앱_경로(self):
        _, resp = self.call("POST", "/guardian-reports/daily", req(user_id="u_g3"))
        rid = resp["report_id"]
        self.call("POST", f"/mock/guardian-reports/{rid}/send", {})
        status, listed = self.call("GET", "/guardian/seniors/u_g3/reports?user_id=u_789")
        self.assertEqual((status, [r["report_id"] for r in listed["reports"]]), (200, [rid]))
        status, d = self.call("GET", f"/guardian/reports/{rid}?user_id=u_789")
        self.assertEqual((status, d["senior_name"], d["sections"]), (200, "어르신", {}))
        status, o = self.call("POST", f"/guardian/reports/{rid}/opened", {"user_id": "u_789"})
        self.assertEqual((status, o["report_id"]), (200, rid))

    def test_어르신_앱_경로(self):
        _, resp = self.call("POST", "/guardian-reports/daily", req(user_id="u_r1"))
        rid = resp["report_id"]
        status, listed = self.call("GET", "/senior/reports?user_id=u_r1")
        self.assertEqual((status, [r["report_id"] for r in listed["reports"]]), (200, [rid]))
        status, d = self.call("GET", f"/senior/reports/{rid}?user_id=u_r1")
        self.assertEqual((status, set(d["sections"]), d["shared"]["health"]), (200, {"schedule", "health", "mood"}, "private"))

    def test_가짜_장애_헤더(self):
        status, resp = self.call("POST", "/guardian-reports/daily", req(), headers={"X-Mock-Fail": "503"})
        self.assertEqual((status, resp["error"]["code"]), (503, "MOCK_FAILURE"))

    def test_없는_경로(self):
        status, resp = self.call("POST", "/guardian-reports/weekly", req())
        self.assertEqual((status, resp["error"]["code"]), (404, "ROUTE_NOT_FOUND"))

    def test_로그에_건강_문장을_남기지_않음(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.call("POST", "/guardian-reports/daily", req(user_id="u_log"))
        self.assertIn("/guardian-reports/daily", out.getvalue())
        self.assertNotIn(HEALTH, out.getvalue())


if __name__ == "__main__":
    unittest.main()
