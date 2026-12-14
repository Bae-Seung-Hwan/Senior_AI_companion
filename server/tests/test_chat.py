import datetime as dt
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from companion.api_server import Sessions, create_app, flush_forever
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
from companion.conversation import TurnRouter
from companion.reports.models import DayLog
from companion.safety.b_client import UNAVAILABLE, AlertResult
from companion.safety.flow import CHOSEN, NO_WARNING, NOT_OFFERED
from companion.service import CHAT, REMEMBER_REPLIES, CompanionSession
from companion.users import UserApi, UserProfile
from fastapi.testclient import TestClient

from tests.test_b_client import StubB, error
from tests.test_emergency import FALL, conversation, ev
from tests.test_safety import SCAM as FRAUD_SCAM
from tests.test_safety import FakeAlertApi, verdict
from tests.test_safety import conversation as fraud_conversation
from tests.test_usage import SCAM, Clock, FakeUsageApi, gate, router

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

    def test_줄_앞의_숫자는_머리표로_보지_않음(self):
        for text in ("36.5도면 괜찮으신 거예요.", "-5도래요, 따뜻하게 입으세요.", "1.5리터쯤 드세요."):
            self.assertEqual(guard.for_voice("그럼요.\n" + text), "그럼요. " + text)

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


class DuplicateMessageTest(unittest.TestCase):
    """리뷰: 앱이 응답을 못 받아 같은 message_id로 다시 보내면 "네"가 두 번 처리되어 동의 없이 등록됨."""

    def test_같은_message_id는_다시_처리하지_않고_같은_답(self):
        s, _, log = session(todo_replies={"네": "치과 예약, 등록해 두었어요. 은행 가기, 등록해 드릴까요?"})
        first = s.handle("네", "m_2")
        again = s.handle("네", "m_2")
        self.assertEqual(again, first)
        todos = s.router.todos
        self.assertEqual(todos.seen, ["네"])  # 두 번째 "네"로 은행 가기가 등록되지 않음
        self.assertEqual(len(log.turns(first.conversation_id)), 2)  # 기록도 한 번만

    def test_다른_message_id면_같은_말이라도_처리(self):
        s, _, _ = session()
        s.handle("응", "m_1")
        s.handle("응", "m_2")
        self.assertEqual(s.router.todos.seen, ["응", "응"])

    def test_오래된_답은_잊음(self):
        s, _, _ = session()
        for i in range(REMEMBER_REPLIES + 1):
            s.handle("응", f"m_{i}")
        s.handle("응", "m_0")  # 가장 오래된 것은 잊어서 다시 처리
        s.handle("응", f"m_{REMEMBER_REPLIES}")  # 최근 것은 기억
        self.assertEqual(len(s.router.todos.seen), REMEMBER_REPLIES + 2)

    def test_할_일을_처리한_뒤_오류여도_답하고_기억해서_다시_처리하지_않음(self):
        # 리뷰: router가 할 일을 등록한 뒤 기록에서 예외가 나면, 앱이 다시 보낼 때 "네"를 또 처리함
        s, _, log = session(todo_replies={"네": "치과 예약, 등록해 두었어요."})
        log.record = lambda **kw: (_ for _ in ()).throw(OSError("x"))
        with self.assertLogs("companion.service", "ERROR"):
            first = s.handle("네", "m_1")
        self.assertEqual((first.text, first.handled_by), ("치과 예약, 등록해 두었어요.", "todos"))
        self.assertEqual(s.handle("네", "m_1"), first)
        self.assertEqual(s.router.todos.seen, ["네"])

    def test_말벗이_오류면_다시_말해_달라고_함(self):
        s, chat, _ = session()
        chat.reply = lambda **kw: (_ for _ in ()).throw(ValueError("x"))
        with self.assertLogs("companion.service", "ERROR"):
            reply = s.handle("날씨 좋네", "m_1")
        self.assertEqual((reply.text, reply.handled_by), (missed(), CHAT))

    def test_router에서_오류면_기억하지_않고_다시_보낼_때_처리(self):
        s, _, _ = session()
        handle = s.router.handle
        s.router.handle = lambda *a: (_ for _ in ()).throw(OSError("x"))
        with self.assertRaises(OSError):
            s.handle("날씨 좋네", "m_1")
        s.router.handle = handle
        self.assertEqual(s.handle("날씨 좋네", "m_1").handled_by, CHAT)


def emergency_session(api):
    """실제 안전 흐름(SafetyConversation)에 가짜 B를 붙인 세션."""
    usage = FakeUsageApi()
    r = TurnRouter(usage=gate(usage), make_safety=lambda cid: conversation([ev()], api=api), run_later=lambda job: job())
    s = CompanionSession(user_id="u_123", router=r, chat=FakeChat(), log=ConversationLog("u_123"), users=FakeUsers(),
                         clock=Clock(NOW))
    return s, usage


class FlushTest(unittest.TestCase):
    """리뷰: 턴 안에서 4-1이 실패하면 새 대화가 시작될 때까지 보호자에게 알림이 가지 않음."""

    def test_말이_없어도_flush하면_못_보낸_긴급_알림이_감(self):
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE)])  # B 장애
        s, _ = emergency_session(api)
        reply = s.handle(FALL, "m_1")
        self.assertEqual((reply.handled_by, len(api.created)), ("safety", 1))
        self.assertEqual(s.flush(), 0)  # 어르신이 더 말하지 않아도 다시 보냄
        self.assertEqual(len(api.created), 2)
        self.assertEqual(api.created[0]["request_id"], api.created[1]["request_id"])  # 같은 request_id
        self.assertEqual(s.flush(), 0)
        self.assertEqual(len(api.created), 2)  # 다 보냈으면 B를 다시 부르지 않음

    def test_B가_계속_안_되면_남은_수(self):
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE)] * 2)  # 턴 안에서 한 번, 첫 flush에서 한 번
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        self.assertEqual(s.flush(), 1)
        self.assertEqual(s.flush(), 0)

    def test_고른_답도_4_1_뒤에_보냄(self):
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE)])
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        self.assertEqual(s.handle("119 불러 줘", "m_2").action, "call_119")
        self.assertEqual(api.responded, [])  # 4-1이 아직 안 가서 4-2도 못 보냄
        s.flush()
        self.assertEqual(api.responded[0][1]["user_response"], "call_119_requested")

    def test_대화_전이면_아무것도_안_함(self):
        s, _ = emergency_session(FakeAlertApi())
        self.assertEqual(s.flush(), 0)

    def test_말_처리_중에도_세션_잠금을_기다리지_않음(self):
        # 리뷰: B 장애 때 flush가 세션 잠금을 잡고 B를 기다리면 그동안 어르신의 말이 멈춤
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE)])
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        with s.lock:  # 말을 처리하는 중
            done = threading.Event()
            threading.Thread(target=lambda: (s.flush(), done.set()), daemon=True).start()
            self.assertTrue(done.wait(2))
        self.assertEqual(len(api.created), 2)

    def test_말_처리가_보내고_있는_알림은_건너뜀(self):
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE)])
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        alert = s.router.safety.alerts[0]
        with alert.lock:  # 말 처리가 이 알림을 보내는 중
            self.assertEqual(s.flush(), 1)  # 같은 알림을 두 곳에서 보내지 않음
        self.assertEqual(len(api.created), 1)
        self.assertEqual(s.flush(), 0)

    def test_사용량_기록도_다시_보냄(self):
        s, _ = emergency_session(FakeAlertApi())
        flushed = []
        s.router.usage.flush = lambda: flushed.append(1) or 2
        self.assertEqual(s.flush(), 2)
        self.assertEqual(flushed, [1])


class WarningScreenTest(unittest.TestCase):
    """경고 화면(#27): 앱이 경고를 알고(warning), 버튼으로 고름(choose)."""

    def test_경고마다_버튼(self):
        self.assertEqual(conversation([ev()]).warning(), None)  # 경고 전
        c = conversation([ev()])
        c.handle(FALL)
        self.assertEqual(c.warning(), {"type": "emergency",
                                       "choices": ["call_119_requested", "guardian_call_requested", "dismissed"]})
        c = conversation([ev(category="self_harm")])
        c.handle("이제 그만 살고 싶어")
        self.assertEqual(c.warning()["choices"], ["guardian_call_requested", "helpline_109", "dismissed"])
        c = fraud_conversation(verdict())
        c.handle(FRAUD_SCAM)
        self.assertEqual(c.warning(), {"type": "fraud",
                                       "choices": ["guardian_check_requested", "guardian_call_requested", "dismissed"]})

    def test_응급_경고를_알리고_버튼으로_119(self):
        api = FakeAlertApi()
        s, _ = emergency_session(api)
        warned = s.handle(FALL, "m_1")
        self.assertEqual(warned.warning["type"], "emergency")
        result, chose = s.choose("call_119_requested", "m_b1")
        self.assertEqual(result, CHOSEN)
        self.assertEqual((chose.handled_by, chose.action, chose.warning), ("safety", "call_119", None))
        self.assertTrue(chose.text)
        self.assertEqual(api.responded[0][1]["user_response"], "call_119_requested")  # 말로 고른 것과 같이 4-2
        turns = s.log.turns(warned.conversation_id)
        self.assertEqual(turns[-2], (SENIOR, "(화면 버튼) 119 불러 줘"))
        self.assertEqual(turns[-1], (AI, chose.text))

    def test_같은_message_id로_다시_누르면_한_번만(self):
        api = FakeAlertApi()
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        first = s.choose("dismissed", "m_b1")
        self.assertEqual(s.choose("dismissed", "m_b1"), first)
        self.assertEqual(len(api.responded), 1)

    def test_지금_경고에_없는_버튼은_B에_보내지_않음(self):
        api = FakeAlertApi()
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        self.assertEqual(s.choose("guardian_check_requested", "m_b1"), (NOT_OFFERED, None))  # 사기 경고의 버튼
        self.assertEqual(s.choose("helpline_109", "m_b2"), (NOT_OFFERED, None))  # 죽고 싶다는 말의 버튼
        self.assertEqual(api.responded, [])
        self.assertIsNotNone(s.router.safety.awaiting)  # 경고는 그대로 기다림
        self.assertEqual(s.choose("dismissed", "m_b1")[0], CHOSEN)  # 거절한 message_id는 기억하지 않음

    def test_대화_마무리와_버튼이_겹쳐도_한쪽만_보냄(self):
        # 리뷰: 버튼이 경고를 확인한 뒤 대화 마무리(expire)가 먼저 무응답을 보내면 선택이 사라지고 빈 답이 감
        api = FakeAlertApi()
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        safety = s.router.safety
        expired = threading.Event()
        respond = safety.respond

        def slow_respond(choice):
            t = threading.Thread(target=lambda: (safety.expire(), expired.set()), daemon=True)
            t.start()  # 버튼이 대답을 보내는 중에 마무리가 끼어듦
            self.assertFalse(expired.wait(0.2))  # 버튼이 끝날 때까지 기다림
            return respond(choice)

        safety.respond = slow_respond
        result, reply = s.choose("call_119_requested", "m_b1")
        safety.respond = respond
        self.assertTrue(expired.wait(2))
        self.assertEqual((result, reply.action), (CHOSEN, "call_119"))
        self.assertEqual([body["user_response"] for _, body in api.responded], ["call_119_requested"])

    def test_마무리가_먼저면_버튼은_경고_없음(self):
        api = FakeAlertApi()
        s, _ = emergency_session(api)
        s.handle(FALL, "m_1")
        s.router.safety.expire()
        self.assertEqual(s.choose("dismissed", "m_b1"), (NO_WARNING, None))
        self.assertEqual([body["user_response"] for _, body in api.responded], ["no_response"])

    def test_기다리는_경고가_없으면_None(self):
        s, _ = emergency_session(FakeAlertApi())
        self.assertEqual(s.choose("dismissed", "m_b0"), (NO_WARNING, None))  # 대화 전
        s.handle(FALL, "m_1")
        s.handle("119 불러 줘", "m_2")  # 말로 이미 고름
        self.assertEqual(s.choose("call_119_requested", "m_b1"), (NO_WARNING, None))

    def test_말로_고르면_경고가_사라짐(self):
        s, _ = emergency_session(FakeAlertApi())
        self.assertIsNotNone(s.handle(FALL, "m_1").warning)
        self.assertIsNone(s.handle("119 불러 줘", "m_2").warning)


class RouterFlushErrorTest(unittest.TestCase):
    """리뷰: 뒤에서 도는 _retire가 예외로 끝나면 앞 대화의 못 보낸 알림이 버려짐."""

    def test_앞_대화_마무리가_예외여도_버리지_않고_다시_보냄(self):
        clock = Clock()
        r, _, made = router(clock=clock)
        r.handle("안녕")
        first = made["safety"][0][1]
        first.expire = lambda: (_ for _ in ()).throw(ValueError("x"))
        clock.advance(minutes=11)
        with self.assertLogs("companion.conversation", "ERROR"):
            r.handle("또 왔어")
        self.assertEqual(r.retired, [first])
        self.assertEqual(r.flush(), 0)  # 다시 보내 보니 다 감
        self.assertEqual(r.retired, [])

    def test_하나가_예외여도_나머지는_보내고_원문은_남기지_않음(self):
        secret = "넘어져서 " + "못 일어나겠어"
        r, _, made = router()
        r.handle("안녕")
        current = made["safety"][0][1]
        current.flush = lambda: (_ for _ in ()).throw(OSError(secret))
        flushed = []
        r.usage.flush = lambda: flushed.append(1) or 0
        with self.assertLogs("companion.conversation", "ERROR") as logs:
            self.assertEqual(r.flush(), 1)  # 실패한 것은 못 보낸 것으로 셈
        self.assertEqual(flushed, [1])
        self.assertNotIn(secret, "".join(logs.output))


class SessionsFlushTest(unittest.TestCase):
    def test_한_분이_실패해도_다른_분은_보내고_원문은_남기지_않음(self):
        secret = "넘어져서 " + "못 일어나겠어"

        class Broken:
            def flush(self):
                raise OSError(secret)

        class Ok:
            flushed = 0

            def flush(self):
                self.flushed += 1
                return 1

        ok = Ok()
        sessions = Sessions(lambda uid: Broken() if uid == "u_1" else ok)
        sessions.get("u_1"), sessions.get("u_2")
        with self.assertLogs("companion.api_server", "ERROR") as logs:
            self.assertEqual(sessions.flush(), 1)
        self.assertEqual(ok.flushed, 1)
        self.assertNotIn(secret, "".join(logs.output))

    def test_멈추라고_할_때까지_주기적으로(self):
        calls, stop = [], threading.Event()

        class Counting:
            def flush(self):
                calls.append(1)
                if len(calls) == 3:
                    stop.set()
                return 0

        t = threading.Thread(target=flush_forever, args=(Counting(), stop, 0.01))
        t.start()
        t.join(timeout=2)
        self.assertFalse(t.is_alive())
        self.assertEqual(len(calls), 3)


class ApiServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.made = []

        def factory(uid):
            s, _, _ = session()
            cls.made.append(uid)
            return s

        cls.client = TestClient(create_app(Sessions(factory), flush_every=None))

    def post(self, body, path="/conversation/turns"):
        if isinstance(body, bytes):
            r = self.client.post(path, content=body, headers={"Content-Type": "application/json"})
        else:
            r = self.client.post(path, json=body)
        return r.status_code, r.json()

    def test_한_마디_주고받기(self):
        status, body = self.post({"user_id": "u_123", "text": "오늘 날씨 좋네", "message_id": "m_a1"})
        self.assertEqual(status, 200)
        self.assertEqual(body, {"reply": "그러셨군요.", "handled_by": CHAT, "conversation_id": "c_1",
                                "action": None, "warning": None, "todo_card": None, "todo_result": None})
        self.post({"user_id": "u_123", "text": "산책 갈까", "message_id": "m_a2"})
        self.assertEqual(self.made.count("u_123"), 1)  # 같은 분은 같은 세션

    def test_잘못된_요청(self):
        for body in (b"{", [], {"text": "안녕"}, {"user_id": "123", "text": "안녕"}, {"user_id": "u_1", "text": " "},
                     {"user_id": "u_1", "text": "가" * 1001}, {"user_id": "u_1", "text": "안녕", "message_id": 3},
                     {"user_id": "u_1", "text": "안녕"}, {"user_id": "u_1", "text": "안녕", "message_id": ""},
                     {"user_id": "u_1", "text": "안녕", "message_id": "m 1"},
                     {"user_id": "u_1", "text": "안녕", "message_id": "m" * 65},
                     {"user_id": "u_1\n", "text": "안녕", "message_id": "m_1"},  # 파일 이름에 줄바꿈이 들어감
                     {"user_id": "u_1", "text": "안녕", "message_id": "m_1\n"},
                     {"user_id": 123, "text": "안녕", "message_id": "m_1"}):
            status, resp = self.post(body)
            self.assertEqual((status, resp["error"]["code"]), (400, "INVALID_REQUEST"), body)
        self.assertEqual(self.post({"user_id": "u_1", "text": "안녕", "message_id": "m_1"}, path="/x")[0], 404)

    def test_잘못된_칸마다_알맞은_안내(self):
        cases = (({"user_id": "123", "text": "안녕", "message_id": "m_1"}, "user_id"),
                 ({"user_id": "u_1", "text": " ", "message_id": "m_1"}, "text"),
                 ({"user_id": "u_1", "text": "안녕"}, "message_id"))
        for body, field in cases:
            self.assertIn(field, self.post(body)[1]["error"]["message"], body)

    def test_같은_message_id로_다시_보내면_같은_답(self):
        body = {"user_id": "u_dup", "text": "오늘 날씨 좋네", "message_id": "m_d1"}
        self.assertEqual(self.post(body), self.post(body))

    def test_본문_길이가_이상하면_기다리지_않고_거절(self):
        for length in ("-1", "abc", "2000000000", "0"):
            r = self.client.post("/conversation/turns", content=b"", headers={"Content-Length": length})
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (400, "INVALID_REQUEST"), length)

    def test_상태_확인(self):
        r = self.client.get("/health")
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok"}))

    def test_없는_방법은_예전처럼_없는_주소(self):
        r = self.client.get("/conversation/turns")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (404, "ROUTE_NOT_FOUND"))

    def test_없는_주소는_본문이_없어도_404(self):
        r = self.client.post("/x", content=b"")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (404, "ROUTE_NOT_FOUND"))

    def test_Content_Type이_JSON이_아니어도_받음(self):
        # curl -d 처럼 form 형식 헤더로 보내도 예전 서버처럼 본문을 JSON으로 읽는다
        body = '{"user_id": "u_form", "text": "안녕", "message_id": "m_f1"}'.encode()
        for ctype in ("application/x-www-form-urlencoded", "text/plain"):
            r = self.client.post("/conversation/turns", content=body, headers={"Content-Type": ctype})
            self.assertEqual((r.status_code, r.json()["handled_by"]), (200, CHAT), ctype)

    def test_API_문서는_기본으로_꺼짐(self):
        self.assertEqual(self.client.get("/docs").status_code, 404)
        self.assertEqual(self.client.get("/openapi.json").status_code, 404)
        on = TestClient(create_app(Sessions(lambda uid: None), flush_every=None, docs=True))
        schema = on.get("/openapi.json").json()
        body = schema["paths"]["/conversation/turns"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(set(body["required"]), {"user_id", "text", "message_id"})

    def test_CORS는_기본으로_꺼져_있고_준_출처만_허용(self):
        # 앱을 웹(npm run web)으로 띄워 개발할 때만 켬. 폰 앱은 CORS를 보지 않음
        origin = {"Origin": "http://localhost:8081"}
        r = self.client.post("/conversation/turns", json={"user_id": "u_c", "text": "안녕", "message_id": "m_c1"},
                             headers=origin)
        self.assertNotIn("access-control-allow-origin", r.headers)
        on = TestClient(create_app(Sessions(lambda uid: None),
                                   flush_every=None, cors_origins=("http://localhost:8081",)))
        pre = on.options("/conversation/turns", headers={**origin, "Access-Control-Request-Method": "POST",
                                                         "Access-Control-Request-Headers": "content-type"})
        self.assertEqual(pre.status_code, 200)
        self.assertEqual(pre.headers["access-control-allow-origin"], "http://localhost:8081")
        other = on.options("/conversation/turns", headers={"Origin": "http://evil.example",
                                                           "Access-Control-Request-Method": "POST"})
        self.assertNotIn("access-control-allow-origin", other.headers)
        # 본문 길이에서 거절한 응답(limit_body)에도 헤더가 붙어야 앱이 "다시 보내기" 대신 제대로 안내함
        big = on.post("/conversation/turns", content=b"x" * 20000,
                      headers={**origin, "Content-Type": "application/json"})
        self.assertEqual((big.status_code, big.headers.get("access-control-allow-origin")),
                         (400, "http://localhost:8081"))


class ApiServerChoiceTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeAlertApi()
        self.client = TestClient(create_app(Sessions(lambda uid: emergency_session(self.api)[0]), flush_every=None))

    def test_경고를_받고_버튼으로_고름(self):
        r = self.client.post("/conversation/turns", json={"user_id": "u_123", "text": FALL, "message_id": "m_1"})
        self.assertEqual(r.json()["warning"]["choices"][0], "call_119_requested")
        r = self.client.post("/conversation/safety-choice",
                             json={"user_id": "u_123", "choice": "call_119_requested", "message_id": "m_b1"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.json()["action"], r.json()["warning"]), ("call_119", None))
        r = self.client.post("/conversation/safety-choice",
                             json={"user_id": "u_123", "choice": "dismissed", "message_id": "m_b2"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "NO_WARNING"))

    def test_지금_경고에_없는_선택은_409(self):
        self.client.post("/conversation/turns", json={"user_id": "u_123", "text": FALL, "message_id": "m_1"})
        r = self.client.post("/conversation/safety-choice",
                             json={"user_id": "u_123", "choice": "guardian_check_requested", "message_id": "m_b1"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "CHOICE_NOT_OFFERED"))
        self.assertEqual(self.api.responded, [])

    def test_잘못된_선택(self):
        for body in ({"user_id": "u_123", "choice": "no_response", "message_id": "m_1"},  # 버튼이 아님
                     {"user_id": "u_123", "choice": "pending", "message_id": "m_1"},
                     {"user_id": "u_123", "choice": "dismissed"},
                     {"user_id": "123", "choice": "dismissed", "message_id": "m_1"}):
            r = self.client.post("/conversation/safety-choice", json=body)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (400, "INVALID_REQUEST"), body)
        r = self.client.post("/conversation/safety-choice", json={"user_id": "u_1", "choice": "x", "message_id": "m_1"})
        self.assertIn("choice", r.json()["error"]["message"])


class ApiServerErrorTest(unittest.TestCase):
    def test_처리_중_오류는_JSON_500이고_예외_메시지는_남기지_않음(self):
        secret = "오늘 " + "손주가 왔어요"  # 예외 메시지에 원문이 섞인 경우

        class Broken:
            def handle(self, text, message_id=None):
                raise OSError(secret)

        client = TestClient(create_app(Sessions(lambda uid: Broken()), flush_every=None))
        with self.assertLogs("companion.api_server", "ERROR") as logs:
            r = client.post("/conversation/turns", json={"user_id": "u_1", "text": "안녕", "message_id": "m_1"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (500, "INTERNAL"))
        self.assertNotIn(secret, "".join(logs.output))

    def test_경로_밖으로_나온_예외도_다시_던지지_않음(self):
        # Exception 핸들러까지 가면 Starlette가 다시 던져서 uvicorn이 예외 메시지를 로그에 남긴다
        secret = "오늘 " + "손주가 왔어요"
        app = create_app(Sessions(lambda uid: None), flush_every=None)

        @app.get("/boom")
        def boom():
            raise OSError(secret)

        client = TestClient(app)  # 다시 던지면 여기서 예외가 남
        with self.assertLogs("companion.api_server", "ERROR") as logs:
            r = client.get("/boom")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (500, "INTERNAL"))
        self.assertNotIn(secret, "".join(logs.output))


class ApiServerBadReplyTest(unittest.TestCase):
    def test_답_모양이_이상해도_JSON_500(self):
        class Odd:
            def handle(self, text, message_id=None):
                return SimpleNamespace(text="네", handled_by="chat", conversation_id=None, action=None)

        client = TestClient(create_app(Sessions(lambda uid: Odd()), flush_every=None))
        with self.assertLogs("companion.api_server", "ERROR"):
            r = client.post("/conversation/turns", json={"user_id": "u_1", "text": "안녕", "message_id": "m_1"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (500, "INTERNAL"))


class ApiServerFlushTest(unittest.TestCase):
    def test_서버가_켜져_있는_동안_다시_보내기가_돎(self):
        calls = threading.Event()

        class Counting:
            def flush(self):
                calls.set()
                return 0

        sessions = Sessions(lambda uid: Counting())
        sessions.get("u_1")
        with TestClient(create_app(sessions, flush_every=0.01)):  # with: lifespan(시작·끝)을 돌림
            self.assertTrue(calls.wait(2))




def todo_session(*drafts, api=None, clock=None, later=(), safety=None):
    """실제 할 일 흐름(TodoConversation)에 가짜 추출기·B를 붙인 세션.

    drafts: 첫 말에서 뽑힐 할 일. later: 그 뒤 말마다 뽑힐 할 일 목록들. safety: 사기·응급 흐름 (기본은 답하지 않음)
    """
    from tests.test_flow import FakeApi, FakeExtractor, carded
    from tests.test_usage import FakeSafety

    api, clock = api or FakeApi(), clock or Clock(NOW)
    r = TurnRouter(usage=gate(FakeUsageApi(), clock), make_safety=lambda cid: safety or FakeSafety(),
                   make_todos=lambda cid: carded(FakeExtractor(list(drafts), *later), api), run_later=lambda job: job())
    log = ConversationLog("u_123")
    s = CompanionSession(user_id="u_123", router=r, chat=FakeChat(), log=log, users=FakeUsers(), clock=clock)
    return s, api, log


class TodoCardSessionTest(unittest.TestCase):
    def test_버튼은_말로_한_것처럼_기록되고_같은_message_id는_한_번만(self):
        from tests.test_flow import DENTIST

        s, api, log = todo_session(DENTIST)
        first = s.handle("내일 치과 가", "m_1")
        self.assertEqual((first.handled_by, first.todo_card["card_id"]), ("todos", "tc_1"))
        # 말벗이 답해도 카드는 그대로 실려 옴 (앱이 카드를 계속 보이게)
        self.assertIsNone(s.answer_todo("tc_9", "yes", "m_2"))
        reply = s.answer_todo("tc_1", "yes", "m_3")
        self.assertEqual((reply.todo_result["result"], reply.todo_card), ("registered", None))
        self.assertEqual(s.answer_todo("tc_1", "yes", "m_3"), reply)  # 다시 보내도 한 번만
        self.assertEqual(len(api.bodies), 1)
        self.assertEqual(log.turns(first.conversation_id)[-2:], [(SENIOR, "(화면 버튼) 네"), (AI, reply.text)])


    def test_버튼으로만_대답해도_대화가_이어짐(self):
        # 리뷰: 버튼이 마지막으로 말한 때를 바꾸지 않으면, 말한 지 10분이 지나 대화가 끝나고 다음 카드가 사라짐
        from tests.test_flow import DENTIST, PILL

        clock = Clock(NOW)
        s, api, _ = todo_session(DENTIST, PILL, clock=clock)
        s.handle("내일 치과 가고 매일 아침 혈압약", "m_1")
        clock.advance(minutes=9)
        nxt = s.answer_todo("tc_1", "yes", "m_2").todo_card
        self.assertEqual(nxt["title"], "혈압약")
        clock.advance(minutes=9)  # 말한 지 18분, 버튼 누른 지 9분
        s.flush()  # 말이 없어 끝난 대화를 마무리하는 주기
        self.assertEqual(s.answer_todo(nxt["card_id"], "yes", "m_3").todo_result["result"], "registered")
        self.assertEqual(len(api.bodies), 2)
        clock.advance(minutes=11)
        s.flush()
        self.assertIsNone(s.answer_todo("tc_x", "yes", "m_4"))

    def test_마지막_카드의_결과를_못_받았으면_말벗이_답해도_결과를_다시_실음(self):
        # 할 일이 하나뿐이면 다음 카드가 없어 말벗이 답함. 그래도 앱에 남은 카드의 결과 줄을 그리게
        from tests.test_flow import DENTIST

        s, api, _ = todo_session(DENTIST)
        s.handle("내일 치과 가", "m_1")
        s.answer_todo("tc_1", "yes", "m_2")  # 앱은 이 응답을 못 받음
        reply = s.handle("고마워요", "m_3", seen_card="tc_1")
        self.assertEqual((reply.handled_by, reply.todo_card, reply.todo_result["result"]),
                         ("chat", None, "registered"))
        self.assertIsNone(s.handle("고마워요", "m_4", seen_card=None).todo_result)  # 이미 받았으면 다시 보내지 않음
        self.assertEqual(len(api.bodies), 1)

    def test_지난_카드를_보고_한_말의_새_할_일은_줄_세움(self):
        # 자체 리뷰: 다시 여쭐 때 같은 말의 새 할 일("모레 은행도")을 버리면 안 됨
        from tests.test_flow import BANK, DENTIST

        s, _api, _ = todo_session(DENTIST, later=[[BANK]])
        s.handle("내일 치과 가", "m_1")
        again = s.handle("모레 은행 가야 해", "m_2", seen_card=None)
        self.assertEqual((again.todo_card["card_id"], again.todo_card["more"]), ("tc_1", True))
        self.assertEqual(s.answer_todo("tc_1", "yes", "m_3").todo_card["title"], "은행 가기")

    def test_경고가_답해도_못_받은_결과는_실어_보냄(self):
        # 자체 리뷰: 다음 말을 사기·응급 흐름이 받으면 결과 줄이 영영 빠졌음
        from tests.test_flow import DENTIST, PILL
        from tests.test_usage import FakeSafety

        s, _, _ = todo_session(DENTIST, PILL, safety=FakeSafety({"돈 보내래요": "잠깐만요."}))
        s.handle("내일 치과 가고 매일 아침 혈압약", "m_1")
        s.answer_todo("tc_1", "yes", "m_2")  # 앱은 이 응답을 못 받음
        warned = s.handle("돈 보내래요", "m_3", seen_card="tc_1")
        self.assertEqual((warned.text, warned.todo_result["card_id"], warned.todo_card["card_id"]),
                         ("잠깐만요.", "tc_1", "tc_2"))

    def test_오늘_대화를_마무리했으면_카드_버튼도_받지_않음(self):
        from tests.test_flow import DENTIST

        s, api, _ = todo_session(DENTIST)
        s.handle("내일 치과 가", "m_1")
        s.router.conversation.admission = "closed"  # 오늘 횟수를 다 씀
        self.assertIsNone(s.answer_todo("tc_1", "yes", "m_2"))
        self.assertEqual(api.bodies, [])

    def test_지난_카드의_버튼은_대화를_이어_가지_않음(self):
        # 리뷰 P3: 받지 않는 버튼 요청이 마지막으로 말한 때를 바꾸면 대화가 끝없이 이어짐
        from tests.test_flow import DENTIST

        clock = Clock(NOW)
        s, api, _ = todo_session(DENTIST, clock=clock)
        s.handle("내일 치과 가", "m_1")
        clock.advance(minutes=9)
        self.assertIsNone(s.answer_todo("tc_9", "yes", "m_2"))  # 지난 카드
        self.assertIsNone(s.answer_todo("tc_1", "morning", "m_3"))  # 이 단계의 버튼이 아님
        clock.advance(minutes=2)  # 말한 지 11분
        s.flush()
        self.assertIsNone(s.answer_todo("tc_1", "yes", "m_4"))
        self.assertEqual(api.bodies, [])

    def test_앞_카드를_보고_한_말은_다음_카드의_대답이_아님(self):
        # 리뷰 P1: 버튼("네")은 처리됐는데 앱이 응답을 못 받아 앞 카드가 남은 채 "네"라고 하시면
        # 그 말이 다음 할 일 등록이 되면 안 됨 → 지금 카드를 다시 여쭘
        from tests.test_flow import DENTIST, PILL

        s, api, _ = todo_session(DENTIST, PILL)
        s.handle("내일 치과 가고 매일 아침 혈압약", "m_1")
        nxt = s.answer_todo("tc_1", "yes", "m_2").todo_card  # 앱은 이 응답을 못 받음
        stale = s.handle("네", "m_3", seen_card="tc_1")
        self.assertEqual((stale.handled_by, stale.todo_card), ("todos", nxt))
        # 앱이 못 받은 첫 카드의 결과도 다시 실어 보냄 (결과 줄과 상세 링크를 그리게, 리뷰 2차 P3)
        self.assertEqual((stale.todo_result["card_id"], stale.todo_result["result"], stale.todo_result["todo_id"]),
                         ("tc_1", "registered", "t_001"))
        self.assertIn("혈압약", stale.text)
        self.assertEqual(len(api.bodies), 1)
        # 카드가 없는 화면에서 한 말도 마찬가지 (카드를 못 보셨음)
        again = s.handle("네", "m_4", seen_card=None)
        self.assertEqual((again.todo_card, again.todo_result), (nxt, None))
        self.assertEqual(len(api.bodies), 1)
        # 지금 카드를 보고 하신 말은 대답으로 받음
        done = s.handle("네", "m_5", seen_card=nxt["card_id"])
        self.assertEqual((done.todo_result["result"], len(api.bodies)), ("registered", 2))


class ApiServerTodoCardTest(unittest.TestCase):
    def setUp(self):
        from tests.test_flow import DENTIST

        self.client = TestClient(create_app(Sessions(lambda uid: todo_session(DENTIST)[0]), flush_every=None))

    def post(self, path, body):
        r = self.client.post(path, json=body)
        return r.status_code, r.json()

    def test_카드를_받고_버튼으로_대답(self):
        status, body = self.post("/conversation/turns", {"user_id": "u_123", "text": "내일 치과 가", "message_id": "m_1"})
        self.assertEqual(status, 200)
        self.assertEqual(body["todo_card"], {
            "card_id": "tc_1", "stage": "confirm", "title": "치과 예약", "date": "2026-11-25", "date_phrase": "내일",
            "time_phrase": "오후 3시 반", "repeat_phrase": None, "more": False,
        })
        self.assertIsNone(body["todo_result"])
        status, body = self.post("/conversation/todo-answer",
                                 {"user_id": "u_123", "card_id": "tc_1", "answer": "yes", "message_id": "m_2"})
        self.assertEqual((status, body["handled_by"], body["todo_card"]), (200, "todos", None))
        self.assertEqual(body["todo_result"], {"card_id": "tc_1", "result": "registered", "todo_id": "t_001",
                                               "next_at": "2026-11-25T15:30:00+09:00", "reminder": True,
                                               "existing_todo_id": None})
        status, body = self.post("/conversation/todo-answer",
                                 {"user_id": "u_123", "card_id": "tc_1", "answer": "no", "message_id": "m_3"})
        self.assertEqual((status, body["error"]["code"]), (409, "CARD_GONE"))

    def test_말에도_보고_있던_카드를_실어_보냄(self):
        self.post("/conversation/turns", {"user_id": "u_123", "text": "내일 치과 가", "message_id": "m_1"})
        status, body = self.post("/conversation/turns",
                                 {"user_id": "u_123", "text": "네", "message_id": "m_2", "card_id": None})
        self.assertEqual((status, body["todo_card"]["card_id"], body["todo_result"]), (200, "tc_1", None))
        status, body = self.post("/conversation/turns",
                                 {"user_id": "u_123", "text": "네", "message_id": "m_3", "card_id": "tc_1"})
        self.assertEqual((status, body["todo_result"]["result"]), (200, "registered"))
        status, body = self.post("/conversation/turns",
                                 {"user_id": "u_123", "text": "네", "message_id": "m_4", "card_id": "tc 1"})
        self.assertEqual((status, body["error"]["code"]), (400, "INVALID_REQUEST"))

    def test_잘못된_대답(self):
        for body in ({"user_id": "u_123", "card_id": "tc_1", "answer": "maybe", "message_id": "m_1"},
                     {"user_id": "u_123", "card_id": "tc 1", "answer": "yes", "message_id": "m_1"},
                     {"user_id": "u_123", "card_id": "tc_1", "answer": "yes"}):
            status, resp = self.post("/conversation/todo-answer", body)
            self.assertEqual((status, resp["error"]["code"]), (400, "INVALID_REQUEST"), body)


if __name__ == "__main__":
    unittest.main()
