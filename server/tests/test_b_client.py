import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from companion.todos.b_client import (
    CREATED,
    DUPLICATE,
    REJECTED,
    REPLAYED,
    UNAVAILABLE,
    USER_NOT_FOUND,
    TodoApi,
)

OK_BODY = {"todo_id": "t_001", "title": "치과 예약", "next_at": "2026-11-25T15:30:00+09:00", "reminder": True}


class StubB:
    """정해 둔 응답을 차례로 돌려주는 가짜 B 서버. 받은 요청 본문을 기록한다. 다른 경로면 404.

    prefix=True면 path로 시작하는 경로를 모두 받는다 (PATCH /alerts/{id}). requests에 (메서드, 경로)를 남긴다.
    """

    def __init__(self, path="/todos", prefix=False):
        self.responses = []
        self.received = []
        self.requests = []
        self.auth = []  # 받은 Authorization 헤더 (없으면 None)
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                stub.received.append(json.loads(self.rfile.read(length)) if length else None)
                stub.requests.append((self.command, self.path))
                stub.auth.append(self.headers.get("Authorization"))
                if not (self.path.startswith(path) if prefix else self.path == path):
                    status, body = 404, {"error": {"code": "ROUTE_NOT_FOUND", "message": self.path}}
                else:
                    status, body = stub.responses.pop(0)
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_PATCH = do_POST
            do_GET = do_POST  # GET은 본문이 없어서 received에 None

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def error(code, **extra):
    return {"error": {"code": code, "message": "…", **extra}}


class TodoApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = StubB()

    @classmethod
    def tearDownClass(cls):
        cls.b.server.shutdown()

    def setUp(self):
        self.b.responses.clear()
        self.b.received.clear()
        self.slept = []
        self.api = TodoApi(self.b.url, sleep=self.slept.append)

    def register(self):
        return self.api.register({"request_id": "rid-1", "title": "치과 예약"})

    def test_등록(self):
        self.b.responses.append((201, OK_BODY))
        result = self.register()
        self.assertEqual((result.status, result.todo), (CREATED, OK_BODY))
        self.assertTrue(result.ok)

    def test_재요청은_replayed(self):
        self.b.responses.append((200, OK_BODY))
        self.assertEqual(self.register().status, REPLAYED)

    def test_5xx는_같은_request_id로_재시도(self):
        self.b.responses.extend([(503, error("MOCK_FAILURE")), (500, error("X")), (201, OK_BODY)])
        self.assertEqual(self.register().status, CREATED)
        self.assertEqual(self.slept, [1, 3])
        self.assertEqual({r["request_id"] for r in self.b.received}, {"rid-1"})

    def test_재시도를_다_하면_unavailable(self):
        self.b.responses.extend([(503, error("X"))] * 4)
        self.assertEqual(self.register().status, UNAVAILABLE)
        self.assertEqual(self.slept, [1, 3, 10])
        self.assertEqual(len(self.b.received), 4)

    def test_중복(self):
        self.b.responses.append((409, error("DUPLICATE_TODO", existing_todo_id="t_007")))
        result = self.register()
        self.assertEqual((result.status, result.existing_todo_id), (DUPLICATE, "t_007"))
        self.assertEqual(self.slept, [])

    def test_4xx는_재시도하지_않음(self):
        self.b.responses.append((400, error("INVALID_DATE")))
        result = self.register()
        self.assertEqual((result.status, result.error_code), (REJECTED, "INVALID_DATE"))
        self.b.responses.append((404, error("USER_NOT_FOUND")))
        self.assertEqual(self.register().status, USER_NOT_FOUND)
        self.assertEqual(self.slept, [])

    def test_에러_본문이_객체가_아니어도_죽지_않음(self):
        self.b.responses.append((400, {"error": "bad request"}))
        self.assertEqual(self.register().status, REJECTED)
        self.b.responses.append((409, ["x"]))
        self.assertEqual(self.register().status, REJECTED)

    def test_성공인데_객체가_아니면_재시도(self):
        self.b.responses.extend([(201, ["x"]), (201, OK_BODY)])
        result = self.register()
        self.assertEqual((result.status, self.slept), (CREATED, [1]))

    def test_음성용은_짧게_기다림(self):
        api = TodoApi.for_voice(self.b.url, sleep=self.slept.append)
        self.b.responses.extend([(503, error("X"))] * 2)
        self.assertEqual(api.register({"request_id": "rid"}).status, UNAVAILABLE)
        self.assertEqual((self.slept, len(self.b.received), api.timeout), ([1], 2, 3.0))

    def test_연결_안_됨(self):
        api = TodoApi("http://127.0.0.1:9", timeout=0.5, sleep=self.slept.append)
        self.assertEqual(api.register({"request_id": "rid"}).status, UNAVAILABLE)
        self.assertEqual(self.slept, [1, 3, 10])


class ServerKeyTest(unittest.TestCase):
    """A → B 서버 키 (docs/tech-stack.md 2장). B 배포 서버는 키가 없거나 틀리면 401."""

    @classmethod
    def setUpClass(cls):
        cls.b = StubB(path="/", prefix=True)

    @classmethod
    def tearDownClass(cls):
        cls.b.server.shutdown()

    def setUp(self):
        self.b.responses.clear()
        self.b.auth.clear()
        self.slept = []

    def env(self, key):
        return mock.patch.dict(os.environ, {"B_SERVER_KEY": key})

    def test_키가_있으면_Bearer로_보냄(self):
        self.b.responses.append((201, OK_BODY))
        with self.env("k1"):
            api = TodoApi(self.b.url, sleep=self.slept.append)
        api.register({"request_id": "rid"})
        self.assertEqual(self.b.auth, ["Bearer k1"])

    def test_키는_환경_변수에서_읽음(self):
        self.b.responses.extend([(201, OK_BODY), (201, OK_BODY)])
        with self.env("from-env"):
            TodoApi(self.b.url, sleep=self.slept.append).register({"request_id": "rid"})
        with self.env(""):  # 비어 있으면 보내지 않음 (mock·로컬 개발)
            TodoApi(self.b.url, sleep=self.slept.append).register({"request_id": "rid"})
        self.assertEqual(self.b.auth, ["Bearer from-env", None])

    def test_401이면_할_일은_잠깐_뒤로_안내하고_키_값은_로그에_없음(self):
        self.b.responses.append((401, error("UNAUTHORIZED")))
        with self.env("secret-key"):
            api = TodoApi(self.b.url, sleep=self.slept.append)
        with self.assertLogs("companion.b_http", "ERROR") as logs:
            result = api.register({"request_id": "rid"})
        self.assertEqual((result.status, result.error_code, self.slept), (UNAVAILABLE, "UNAUTHORIZED", []))
        self.assertNotIn("secret-key", "".join(logs.output))

    def test_401이면_요약은_버리지_않고_다시_보낼_상태(self):
        from companion.reports.b_client import UNAVAILABLE as REPORT_UNAVAILABLE
        from companion.reports.b_client import ReportApi

        self.b.responses.append((401, error("UNAUTHORIZED")))
        with self.assertLogs("companion.b_http", "ERROR"):
            result = ReportApi(self.b.url, sleep=self.slept.append).submit({"request_id": "rid"})
        self.assertEqual(result.status, REPORT_UNAVAILABLE)

    def test_401이면_긴급_알림은_포기하지_않음(self):
        from companion.safety.b_client import PERMANENT_FAILURES, AlertApi

        self.b.responses.append((401, error("UNAUTHORIZED")))
        with self.assertLogs("companion.b_http", "ERROR"):
            result = AlertApi(self.b.url, sleep=self.slept.append).create({"request_id": "rid"})
        self.assertNotIn(result.status, PERMANENT_FAILURES)

    def test_403은_키_문제가_아니라_거절로_다시_보내지_않음(self):
        from companion.safety.b_client import PERMANENT_FAILURES, AlertApi
        from companion.todos.b_client import REJECTED

        self.b.responses.append((403, error("NOT_SENIOR")))
        result = TodoApi(self.b.url, sleep=self.slept.append).register({"request_id": "rid"})
        self.assertEqual((result.status, result.error_code, self.slept), (REJECTED, "NOT_SENIOR", []))

        self.b.responses.append((403, error("NOT_SENIOR")))
        result = AlertApi(self.b.url, sleep=self.slept.append).create({"request_id": "rid"})
        self.assertIn(result.status, PERMANENT_FAILURES)


if __name__ == "__main__":
    unittest.main()
