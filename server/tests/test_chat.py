import datetime as dt
import http.client
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from companion.api_server import Sessions, make_handler
from companion.chat import guard
from companion.chat.engine import (
    FALLBACK,
    LLM,
    ChatEngine,
    listening,
    missed,
    to_messages,
)
from companion.chat.persona import context_block
from companion.chat.store import AI, SENIOR, ConversationLog
from companion.clock import KST
from companion.reports.models import DayLog
from companion.service import CHAT, CompanionSession
from companion.users import UserApi, UserProfile

from tests.test_b_client import StubB, error
from tests.test_usage import SCAM, Clock, router

NOW = dt.datetime(2026, 11, 30, 15, 20, tzinfo=KST)
PROFILE = UserProfile("u_123", "김영자 님", ("딸",))


class ApiError(Exception):
    pass


def message(text="그러셨군요. 손주가 오니 좋으셨겠어요.", stop_reason="end_turn"):
    blocks = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)]
    return SimpleNamespace(stop_reason=stop_reason, content=blocks)


class FakeClient:
    """messages.create에 넘긴 값을 남기고, 정해 둔 응답(또는 예외)을 차례로 돌려준다."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        result = self.results.pop(0) if self.results else message()
        if isinstance(result, Exception):
            raise result
        return result


def engine(*results):
    client = FakeClient(*results)
    return ChatEngine(client, api_errors=(ApiError,)), client


HISTORY = [(SENIOR, "오늘 손주가 다녀갔어요")]


class ToMessagesTest(unittest.TestCase):
    def test_역할_바꾸기와_합치기(self):
        history = [(AI, "좋은 아침이에요."), (SENIOR, "안녕"), (SENIOR, "밥 먹었어"), (AI, "잘하셨어요."),
                   (SENIOR, "고마워")]
        self.assertEqual(to_messages(history), [
            {"role": "user", "content": "안녕\n밥 먹었어"},
            {"role": "assistant", "content": "잘하셨어요."},
            {"role": "user", "content": "고마워"},
        ])

    def test_오래된_말은_빼고_어르신_말로_시작(self):
        history = [(SENIOR, f"말{i}") if i % 2 == 0 else (AI, f"답{i}") for i in range(10)]
        messages = to_messages(history, limit=5)
        self.assertEqual(messages[0], {"role": "user", "content": "말6"})
        self.assertEqual(len(messages), 4)  # 답5를 빼고 말6·답7·말8·답9


class GuardTest(unittest.TestCase):
    def test_진단처럼_들리는_말(self):
        self.assertEqual(guard.banned_words("치매 증상일 수 있어요"), ["치매", "증상"])
        self.assertEqual(guard.banned_words("보청기를 써 보세요"), ["보청기"])
        for ok in ("당뇨약 잘 챙겨 드셨네요.", "평소와 다르시면 병원에서 상담해 보세요.", "혈압을 재 보셨군요."):
            self.assertEqual(guard.banned_words(ok), [], ok)

    def test_음성으로_읽기_좋게(self):
        self.assertEqual(guard.for_voice("**좋아요!** 😊\n- 산책하기\n- 물 마시기"), "좋아요! 산책하기 물 마시기")
        self.assertEqual(guard.for_voice("1. 첫째\n2) 둘째"), "첫째 둘째")

    def test_뜻이_있는_기호는_남김(self):
        for text in ("2~3분 정도 쉬어 보세요.", "3~4시쯤 오세요.", "사과_배"):
            self.assertEqual(guard.for_voice(text), text)


class PersonaTest(unittest.TestCase):
    def test_호칭과_가족과_앞선_이야기(self):
        text = context_block(PROFILE, NOW, [(SENIOR, "아침에 약 먹었어"), (AI, "잘하셨어요.")])
        self.assertIn("호칭: 김영자 님", text)
        self.assertIn("연결된 가족: 딸", text)
        self.assertIn("11월 30일 월요일 오후 3시 20분", text)
        self.assertIn("어르신: 아침에 약 먹었어", text)

    def test_호칭이_없으면_어르신(self):
        self.assertIn("호칭: 어르신", context_block(UserProfile("u_1"), NOW))


class EngineTest(unittest.TestCase):
    def test_답과_요청_모양(self):
        e, client = engine()
        r = e.reply(history=HISTORY, profile=PROFILE, now=NOW)
        self.assertEqual((r.text, r.source), ("그러셨군요. 손주가 오니 좋으셨겠어요.", LLM))
        call = client.calls[0]
        self.assertEqual(call["model"], "claude-haiku-5-5")
        self.assertEqual(call["output_config"], {"effort": "low"})
        self.assertEqual(call["messages"], [{"role": "user", "content": "오늘 손주가 다녀갔어요"}])
        self.assertIn("김영자 님", call["system"][1]["text"])
        self.assertNotIn("thinking", call)  # Haiku 5.5 기본(adaptive)

    def test_의료_표현이면_한_번_다시_쓰게_함(self):
        e, client = engine(message("치매 증상일 수 있어요."), message("깜빡하셔서 속상하셨겠어요."))
        r = e.reply(history=HISTORY, profile=PROFILE, now=NOW)
        self.assertEqual((r.text, r.source), ("깜빡하셔서 속상하셨겠어요.", LLM))
        retry = client.calls[1]["messages"]
        self.assertEqual(retry[-1]["role"], "system")
        self.assertIn("치매, 증상", retry[-1]["content"])
        self.assertNotIn("치매 증상일 수 있어요", json.dumps(retry, ensure_ascii=False))  # 나쁜 답은 다시 안 보냄

    def test_다시_써도_의료_표현이면_기본_말(self):
        e, _ = engine(message("치매일 수 있어요."), message("진단을 받아 보세요."))
        r = e.reply(history=HISTORY, profile=PROFILE, now=NOW)
        self.assertEqual((r.text, r.source, r.problem), (listening(), FALLBACK, "medical"))

    def test_API_오류_거절_잘림(self):
        cases = [(ApiError("x"), missed(), "api_error"),
                 (message("", stop_reason="refusal"), listening(), "refusal"),
                 (message("그러셨군요. 그런데 손주가", stop_reason="max_tokens"), listening(), "truncated"),
                 (message("   "), listening(), "empty")]
        for result, text, problem in cases:
            e, _ = engine(result)
            r = e.reply(history=HISTORY, profile=PROFILE, now=NOW)
            self.assertEqual((r.text, r.source, r.problem), (text, FALLBACK, problem), problem)

    def test_어르신_말이_없으면_부르지_않음(self):
        e, client = engine()
        self.assertEqual(e.reply(history=[(AI, "안녕하세요")], profile=PROFILE, now=NOW).problem, "empty")
        self.assertEqual(client.calls, [])


class StoreTest(unittest.TestCase):
    def test_하루_요약_배치가_읽는_형식(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = ConversationLog("u_123", Path(tmp))
            started = NOW
            log.record(conversation_id="c_1", started_at=started, speaker=SENIOR, text="안녕", at=NOW)
            log.record(conversation_id="c_1", started_at=started, speaker=AI, text="안녕하세요.", at=NOW,
                       handled_by=CHAT)
            day = DayLog.from_dict(json.loads(log.path(NOW.date()).read_text(encoding="utf-8")))
            self.assertEqual((day.user_id, day.date, day.conversation_count), ("u_123", NOW.date(), 1))
            self.assertEqual([t.text for t in day.conversations[0].turns], ["안녕", "안녕하세요."])
            # 서버를 다시 켜도 이어서 기록
            again = ConversationLog("u_123", Path(tmp))
            self.assertEqual(again.earlier_today("c_2", NOW.date()), [(SENIOR, "안녕"), (AI, "안녕하세요.")])

    def test_자정을_넘긴_대화는_시작한_날에(self):
        log = ConversationLog("u_123")
        start = dt.datetime(2026, 11, 30, 23, 58, tzinfo=KST)
        log.record(conversation_id="c_1", started_at=start, speaker=SENIOR, text="잘 자", at=start)
        log.record(conversation_id="c_1", started_at=start, speaker=AI, text="편히 주무세요.",
                   at=start + dt.timedelta(minutes=3))
        self.assertEqual(len(log.turns("c_1")), 2)
        self.assertEqual(log.earlier_today("c_9", dt.date(2026, 12, 1)), [])

    def test_깨진_파일은_옆에_두고_새로(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "u_123_2026-11-30.json"
            path.write_text("{깨짐", encoding="utf-8")
            log = ConversationLog("u_123", Path(tmp))
            log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="안녕", at=NOW)
            self.assertEqual(len(list(Path(tmp).glob("u_123_2026-11-30.broken-*.json"))), 1)
            self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["conversations"]), 1)


class StoreFailureTest(unittest.TestCase):
    def test_읽기만_실패하면_파일을_옮기거나_덮어쓰지_않음(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = ConversationLog("u_123", Path(tmp))
            log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="안녕", at=NOW)
            before = log.path(NOW.date()).read_text(encoding="utf-8")
            locked = ConversationLog("u_123", Path(tmp))
            original = Path.read_text

            def fail(self, *a, **kw):
                raise PermissionError("잠김")

            Path.read_text = fail
            try:
                locked.record(conversation_id="c_2", started_at=NOW, speaker=SENIOR, text="또 왔어", at=NOW)
                self.assertEqual(locked.earlier_today("c_9", NOW.date()), [])
            finally:
                Path.read_text = original
            self.assertEqual(log.path(NOW.date()).read_text(encoding="utf-8"), before)
            self.assertEqual(list(Path(tmp).glob("*.broken*")), [])
            # 잠금이 풀리면 이어서 기록
            locked.record(conversation_id="c_2", started_at=NOW, speaker=SENIOR, text="또 왔어", at=NOW)
            self.assertEqual(len(ConversationLog("u_123", Path(tmp)).earlier_today("c_9", NOW.date())), 2)

    def test_깨진_파일이_두_번_나와도_앞의_것을_덮어쓰지_않음(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "u_123_2026-11-30.json"
            for _ in range(2):
                path.write_text("{깨짐", encoding="utf-8")
                ConversationLog("u_123", Path(tmp)).record(conversation_id="c_1", started_at=NOW, speaker=SENIOR,
                                                           text="안녕", at=NOW)
            self.assertEqual(len(list(Path(tmp).glob("*.broken-*.json"))), 2)


class UserApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = StubB(path="/users/", prefix=True)

    @classmethod
    def tearDownClass(cls):
        cls.b.server.shutdown()

    def setUp(self):
        self.b.responses.clear()
        self.b.requests.clear()
        self.clock = Clock(NOW)
        self.api = UserApi(self.b.url, clock=self.clock)

    def test_호칭과_가족_5분_캐시(self):
        body = {"user_id": "u_123", "display_name": "김영자 님",
                "guardians": [{"guardian_id": "u_789", "relation": "딸"}, {"guardian_id": "u_790", "relation": None}]}
        self.b.responses += [(200, body), (200, {**body, "display_name": "영자 님"})]
        self.assertEqual(self.api.profile("u_123"), UserProfile("u_123", "김영자 님", ("딸",)))
        self.assertEqual(self.api.profile("u_123").display_name, "김영자 님")  # 캐시
        self.clock.advance(minutes=6)
        self.assertEqual(self.api.profile("u_123").display_name, "영자 님")
        self.assertEqual(self.b.requests, [("GET", "/users/u_123")] * 2)

    def test_실패하면_기본_호칭_1분_동안_다시_묻지_않음_없으면_None(self):
        self.b.responses += [(500, error("X")), (404, error("USER_NOT_FOUND"))]
        self.assertEqual(self.api.profile("u_123").call_name, "어르신")
        self.assertEqual(self.api.profile("u_123").call_name, "어르신")  # B 장애 때 매번 2초씩 기다리지 않음
        self.assertEqual(len(self.b.requests), 1)
        self.clock.advance(minutes=1)
        self.assertIsNone(self.api.profile("u_123"))


class FakeChat:
    def __init__(self):
        self.calls = []

    def reply(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text="그러셨군요.", source=LLM)


class FakeUsers:
    def profile(self, user_id):
        return PROFILE


def session(**router_kwargs):
    r, _, _ = router(**router_kwargs)
    chat, log = FakeChat(), ConversationLog("u_123")
    clock = Clock(NOW)
    ids = iter(f"m_{i}" for i in range(1, 100))
    s = CompanionSession(user_id="u_123", router=r, chat=chat, log=log, users=FakeUsers(), clock=clock,
                         new_message_id=lambda: next(ids))
    return s, chat, log


class SessionTest(unittest.TestCase):
    def test_다른_기능이_안_받으면_말벗이_맥락과_함께_답함(self):
        s, chat, log = session(todo_replies={"내일 치과 가": "내일 치과, 등록해 드릴까요?"})
        first = s.handle("내일 치과 가")
        self.assertEqual((first.text, first.handled_by), ("내일 치과, 등록해 드릴까요?", "todos"))
        self.assertEqual(chat.calls, [])
        second = s.handle("근데 혼자 가기 싫어")
        self.assertEqual((second.text, second.handled_by), ("그러셨군요.", CHAT))
        # 할 일 흐름이 한 말도 맥락에 들어감
        self.assertEqual(chat.calls[0]["history"], [(SENIOR, "내일 치과 가"), (AI, "내일 치과, 등록해 드릴까요?"),
                                                    (SENIOR, "근데 혼자 가기 싫어")])
        self.assertEqual(chat.calls[0]["profile"], PROFILE)
        self.assertEqual(len(log.turns(second.conversation_id)), 4)

    def test_사기_경고는_말벗을_부르지_않고_기록(self):
        s, chat, log = session(safety_replies={SCAM: "잠깐만요. 가족이라며…"})
        reply = s.handle(SCAM)
        self.assertEqual(reply.handled_by, "safety")
        self.assertEqual(chat.calls, [])
        self.assertEqual(log.turns(reply.conversation_id), [(SENIOR, SCAM), (AI, "잠깐만요. 가족이라며…")])


class ApiServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.made = []

        def factory(uid):
            s, _, _ = session()
            cls.made.append(uid)
            return s

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Sessions(factory)))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def post(self, body, path="/conversation/turns"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_한_마디_주고받기(self):
        status, body = self.post({"user_id": "u_123", "text": "오늘 날씨 좋네"})
        self.assertEqual(status, 200)
        self.assertEqual(body, {"reply": "그러셨군요.", "handled_by": CHAT, "conversation_id": "c_1",
                                "action": None})
        self.post({"user_id": "u_123", "text": "산책 갈까"})
        self.assertEqual(self.made.count("u_123"), 1)  # 같은 분은 같은 세션

    def test_잘못된_요청(self):
        for body in (b"{", [], {"text": "안녕"}, {"user_id": "123", "text": "안녕"}, {"user_id": "u_1", "text": " "},
                     {"user_id": "u_1", "text": "가" * 1001}, {"user_id": "u_1", "text": "안녕", "message_id": 3}):
            status, resp = self.post(body)
            self.assertEqual((status, resp["error"]["code"]), (400, "INVALID_REQUEST"), body)
        self.assertEqual(self.post({"user_id": "u_1", "text": "안녕"}, path="/x")[0], 404)

    def raw(self, content_length):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=3)
        conn.putrequest("POST", "/conversation/turns")
        conn.putheader("Content-Length", content_length)
        conn.endheaders()
        try:
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    def test_본문_길이가_이상하면_기다리지_않고_거절(self):
        for length in ("-1", "abc", "2000000000", "0"):
            status, body = self.raw(length)
            self.assertEqual((status, body["error"]["code"]), (400, "INVALID_REQUEST"), length)


class ApiServerErrorTest(unittest.TestCase):
    def test_처리_중_오류는_JSON_500이고_예외_메시지는_남기지_않음(self):
        secret = "오늘 " + "손주가 왔어요"  # 예외 메시지에 원문이 섞인 경우

        class Broken:
            def handle(self, text, message_id=None):
                raise OSError(secret)

        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Sessions(lambda uid: Broken())))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/conversation/turns",
                                         data=json.dumps({"user_id": "u_1", "text": "안녕"}).encode(), method="POST")
            with (self.assertLogs("companion.api_server", "ERROR") as logs,
                  self.assertRaises(urllib.error.HTTPError) as caught):
                urllib.request.urlopen(req)
            self.assertEqual(caught.exception.code, 500)
            self.assertEqual(json.loads(caught.exception.read())["error"]["code"], "INTERNAL")
            self.assertNotIn(secret, "".join(logs.output))
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
