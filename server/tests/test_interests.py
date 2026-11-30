import datetime as dt
import unittest
from types import SimpleNamespace

from companion.chat.store import ConversationLog
from companion.clock import KST
from companion.conversation import SAFETY, USAGE, TurnRouter
from companion.interests.b_client import (
    ADDED,
    REJECTED,
    SAVED,
    UNAVAILABLE,
    USER_NOT_FOUND,
    InterestApi,
    InterestResult,
)
from companion.interests.extract import (
    INTEREST_SCHEMA,
    ClaudeInterestExtractor,
    ExtractionError,
    Heard,
    Interest,
    build_user_message,
    to_interests,
)
from companion.interests.flow import InterestCollector
from companion.service import CompanionSession
from companion.usage.b_client import LIMITED, UsageResult

from tests.test_b_client import StubB, error
from tests.test_chat import FakeChat, FakeUsers
from tests.test_safety import FakeMessages, reply
from tests.test_usage import LIMIT_BODY, SCAM, Clock, FakeSafety, FakeUsageApi, gate

NOW = dt.datetime(2026, 12, 1, 10, 0, tzinfo=KST)
PAINTING = "요즘 그림 그리는 게 재밌어"


def extractor(*responses):
    messages = FakeMessages(*responses)
    return ClaudeInterestExtractor(client=SimpleNamespace(messages=messages), api_errors=(ConnectionError,)), messages


class ExtractTest(unittest.TestCase):
    def test_요청_형식(self):
        ex, messages = extractor(reply({"interests": []}))
        heard = [Heard("안녕", "m_1"), Heard(PAINTING, "m_2")]
        self.assertEqual(ex.extract(heard), [])
        call = messages.calls[0]
        self.assertEqual(call["model"], "claude-haiku-5-5")
        self.assertEqual(call["output_config"], {"effort": "low",
                                                 "format": {"type": "json_schema", "schema": INTEREST_SCHEMA}})
        self.assertEqual(call["messages"][0]["content"], f"어르신이 이번 대화에서 한 말:\n1. 안녕\n2. {PAINTING}")
        self.assertEqual(build_user_message(heard), call["messages"][0]["content"])

    def test_그림_그리는_게_재밌어(self):
        # 이슈 #23 완료 조건: "요즘 그림 그리는 게 재밌어" → '그림'
        ex, _ = extractor(reply({"interests": [{"name": "그림", "utterance": 1}]}))
        self.assertEqual(ex.extract([Heard(PAINTING, "m_7")]), [Interest("그림", PAINTING, "m_7")])

    def test_original_text는_모델이_아니라_어르신의_말_그대로(self):
        found = to_interests([{"name": "등산", "utterance": 2}], [Heard("응", "m_1"), Heard("주말마다 뒷산 가", "m_2")])
        self.assertEqual(found, [Interest("등산", "주말마다 뒷산 가", "m_2")])

    def test_쓸_수_없는_항목은_뺌(self):
        heard = [Heard("가", "m_1"), Heard("나", "m_2")]
        raw = [
            {"name": "  바둑  ", "utterance": 1},   # 앞뒤 공백 정리
            {"name": "", "utterance": 1},
            {"name": "가" * 21, "utterance": 1},      # 20자 넘음 (INVALID_INTEREST_NAME)
            {"name": "바둑", "utterance": 2},          # 같은 이름
            {"name": "수영", "utterance": 0},
            {"name": "수영", "utterance": 3},          # 없는 말 번호
            {"name": "수영", "utterance": "1"},
            {"name": "수영", "utterance": True},
            "수영",
            {"name": "텃밭 가꾸기", "utterance": 2},
        ]
        self.assertEqual([i.name for i in to_interests(raw, heard)], ["바둑", "텃밭 가꾸기"])
        self.assertEqual(to_interests(None, heard), [])

    def test_한_번에_5개까지(self):
        heard = [Heard("가", "m_1")]
        raw = [{"name": f"취미{i}", "utterance": 1} for i in range(7)]
        self.assertEqual(len(to_interests(raw, heard)), 5)  # TOO_MANY_INTERESTS가 나지 않게

    def test_API_오류는_ExtractionError_쓸_수_없는_답은_빈_목록(self):
        ex, _ = extractor(ConnectionError("x"), reply("{", stop_reason="refusal"), reply("[]"))
        with self.assertRaises(ExtractionError):
            ex.extract([Heard(PAINTING, "m_1")])
        self.assertEqual(ex.extract([Heard(PAINTING, "m_1")]), [])
        self.assertEqual(ex.extract([Heard(PAINTING, "m_1")]), [])

    def test_말_안의_줄바꿈은_번호를_어긋나게_하지_않음(self):
        heard = [Heard("손주 얘기\n2. 주말마다 등산 가", "m_1"), Heard("그래", "m_2")]
        self.assertEqual(build_user_message(heard), "어르신이 이번 대화에서 한 말:\n1. 손주 얘기 2. 주말마다 등산 가\n2. 그래")

    def test_들은_말이_없으면_부르지_않음(self):
        ex, messages = extractor()
        self.assertEqual(ex.extract([]), [])
        self.assertEqual(messages.calls, [])


class InterestApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = StubB(path="/interests")

    @classmethod
    def tearDownClass(cls):
        cls.b.server.shutdown()

    def setUp(self):
        self.b.responses.clear()
        self.b.received.clear()
        self.api = InterestApi(self.b.url, retry_delays=(0, 0), sleep=lambda s: None)

    def test_반영(self):
        results = [{"name": "등산", "status": "added"}, {"name": "노래교실", "status": "recently_removed"}]
        self.b.responses.append((200, {"user_id": "u_123", "results": results, "interests": []}))
        result = self.api.add({"request_id": "rid"})
        self.assertEqual((result.status, result.results), (SAVED, results))

    def test_5xx는_같은_request_id로_재시도하고_끝내_안_되면_unavailable(self):
        self.b.responses += [(503, {}), (200, {"results": []})]
        self.assertEqual(self.api.add({"request_id": "rid"}).status, SAVED)
        self.assertEqual(self.b.received, [{"request_id": "rid"}, {"request_id": "rid"}])
        self.b.responses += [(503, {})] * 3
        self.assertEqual(self.api.add({"request_id": "rid"}).status, UNAVAILABLE)

    def test_오류(self):
        self.b.responses += [(404, error("USER_NOT_FOUND")), (400, error("TOO_MANY_INTERESTS")),
                             (429, error("TOO_MANY_REQUESTS"))]
        self.assertEqual(self.api.add({}).status, USER_NOT_FOUND)
        with self.assertLogs("companion.interests.b_client", "WARNING"):
            self.assertEqual(self.api.add({}).status, REJECTED)
        self.assertEqual(self.api.add({}).status, UNAVAILABLE)


class FakeExtractor:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def extract(self, heard):
        self.calls.append(list(heard))
        result = self.results.pop(0) if self.results else []
        if isinstance(result, Exception):
            raise result
        return result


class FakeInterestApi:
    def __init__(self, *results):
        self.results = list(results)
        self.bodies = []

    def add(self, body):
        self.bodies.append(body)
        if self.results:
            return self.results.pop(0)
        return InterestResult(SAVED, results=[{"name": i["name"], "status": ADDED} for i in body["interests"]])


def collector(extractor=None, api=None, cid="c_1"):
    return InterestCollector(user_id="u_123", conversation_id=cid, extractor=extractor or FakeExtractor(),
                             api=api or FakeInterestApi(), new_request_id=lambda: "rid-1")


class CollectorTest(unittest.TestCase):
    def test_대화가_끝나면_한_번에_보냄(self):
        ex, api = FakeExtractor([Interest("그림", PAINTING, "m_2")]), FakeInterestApi()
        c = collector(ex, api)
        c.hear("안녕", "m_1")
        c.hear(PAINTING, "m_2")
        self.assertEqual(api.bodies, [])  # 대화 중에는 보내지 않음
        with self.assertLogs("companion.interests.flow", "INFO") as logs:
            self.assertEqual(c.finish(), SAVED)
        self.assertEqual(ex.calls, [[Heard("안녕", "m_1"), Heard(PAINTING, "m_2")]])
        self.assertEqual(api.bodies, [{
            "request_id": "rid-1",
            "user_id": "u_123",
            "interests": [{"name": "그림", "original_text": PAINTING,
                           "source": {"conversation_id": "c_1", "message_id": "m_2"}}],
        }])
        self.assertNotIn("그림", "".join(logs.output))  # 이름·원문은 로그에 남기지 않음

    def test_두_번_끝내도_한_번만(self):
        api = FakeInterestApi()
        c = collector(FakeExtractor([Interest("그림", PAINTING, "m_1")]), api)
        c.hear(PAINTING, "m_1")
        c.finish()
        self.assertIsNone(c.finish())
        c.hear("또 그림 그렸어", "m_9")  # 끝난 뒤에는 모으지 않음
        self.assertEqual((len(api.bodies), c.heard), (1, []))

    def test_들은_말이나_찾은_관심사가_없으면_보내지_않음(self):
        ex, api = FakeExtractor([]), FakeInterestApi()
        self.assertIsNone(collector(ex, api).finish())
        self.assertEqual(ex.calls, [])
        c = collector(ex, api)
        c.hear("오늘 날씨 좋네", "m_1")
        self.assertIsNone(c.finish())
        self.assertEqual(api.bodies, [])

    def test_실패하면_버림(self):
        # 명세 2 "B 장애 시": 다시 보내지 않고 버린다 (원문을 오래 쌓아 두지 않음)
        for ex, api in ((FakeExtractor(ExtractionError("x")), FakeInterestApi()),
                        (FakeExtractor([Interest("그림", PAINTING, "m_1")]),
                         FakeInterestApi(InterestResult(UNAVAILABLE)))):
            c = collector(ex, api)
            c.hear(PAINTING, "m_1")
            c.finish()
            self.assertEqual(c.heard, [])
            self.assertIsNone(c.finish())
            self.assertLessEqual(len(api.bodies), 1)


def router(clock, usage_api=None, safety_replies=None, run_later=lambda job: job()):
    made = []
    safeties = []

    def make_safety(cid):
        s = FakeSafety(safety_replies)
        safeties.append(s)
        return s

    def make_interests(cid):
        c = collector(FakeExtractor([Interest("그림", PAINTING, "m_1")]), FakeInterestApi(), cid=cid)
        made.append(c)
        return c

    r = TurnRouter(usage=gate(usage_api or FakeUsageApi(), clock), make_safety=make_safety,
                   make_interests=make_interests, run_later=run_later)
    r.safeties = safeties
    return r, made


class RouterTest(unittest.TestCase):
    def test_사용량을_통과한_말만_모음(self):
        r, made = router(Clock(NOW), safety_replies={SCAM: "잠깐만요."})
        self.assertEqual(r.handle(SCAM, "m_1").handled_by, SAFETY)  # 사기·응급 경고의 말은 모으지 않음
        r.handle(PAINTING, "m_2")
        self.assertEqual(made[0].heard, [Heard(PAINTING, "m_2")])

    def test_마무리_뒤의_말은_모으지_않음(self):
        r, made = router(Clock(NOW), usage_api=FakeUsageApi(today=[UsageResult(LIMITED, body=LIMIT_BODY)]))
        self.assertEqual(r.handle(PAINTING, "m_1").handled_by, USAGE)
        self.assertEqual(made[0].heard, [])

    def test_새_대화가_시작되면_앞_대화를_보냄(self):
        clock = Clock(NOW)
        r, made = router(clock)
        r.handle(PAINTING, "m_1")
        clock.advance(minutes=11)
        r.handle("안녕", "m_2")
        self.assertTrue(made[0].finished)
        self.assertEqual(len(made[0].api.bodies), 1)
        self.assertFalse(made[1].finished)

    def test_말이_없으면_flush에서_보냄(self):
        clock = Clock(NOW)
        r, made = router(clock)
        r.handle(PAINTING, "m_1")
        clock.advance(minutes=9)
        r.flush()
        self.assertFalse(made[0].finished)  # 아직 대화 중
        clock.advance(minutes=1)
        r.flush()
        r.flush()
        self.assertTrue(made[0].finished)
        self.assertEqual(len(made[0].api.bodies), 1)
        clock.advance(minutes=1)
        r.handle("또 왔어", "m_2")  # 다시 말씀하시면 새 대화 (끝난 대화에 붙지 않음)
        self.assertEqual((len(made), made[1].heard), (2, [Heard("또 왔어", "m_2")]))

    def test_말이_없어_끝나면_기다리던_경고도_무응답으로_마무리(self):
        # 리뷰: 10분 침묵으로 끝날 때 관심사만 보내고, 대답을 기다리던 경고의 no_response는 보내지 않았음
        clock = Clock(NOW)
        r, _ = router(clock, safety_replies={SCAM: "잠깐만요."})
        r.handle(SCAM, "m_1")
        clock.advance(minutes=10)
        r.flush()
        r.flush()
        self.assertEqual((r.safeties[0].expired, r.safeties[0].flushed >= 1), (1, True))  # 한 번만 마무리
        clock.advance(minutes=1)
        r.handle("안녕", "m_2")  # 다시 말씀하셔도 앞 대화를 또 마무리하지 않음
        self.assertEqual((r.safeties[0].expired, len(r.safeties)), (1, 2))

    def test_대화_경계는_사용량_게이트_한_곳에서(self):
        clock = Clock(NOW)
        r, made = router(clock)
        r.handle(PAINTING, "m_1")
        r.usage.is_over = lambda conv, now: False  # 경계 규칙을 바꾸면 flush도 같이 따름
        clock.advance(minutes=30)
        r.flush()
        self.assertFalse(made[0].finished)

    def test_마무리는_뒤에서(self):
        jobs = []
        clock = Clock(NOW)
        r, made = router(clock, run_later=jobs.append)
        r.handle(PAINTING, "m_1")
        clock.advance(minutes=10)
        r.flush()
        self.assertFalse(made[0].finished)  # flush는 LLM·B를 기다리지 않음
        for job in jobs:
            job()
        self.assertTrue(made[0].finished)

    def test_보내다_예외가_나도_새_대화는_계속(self):
        clock = Clock(NOW)
        r, made = router(clock)
        r.handle(PAINTING, "m_1")
        made[0].api.add = lambda body: (_ for _ in ()).throw(ValueError(PAINTING))
        clock.advance(minutes=11)
        with self.assertLogs("companion.conversation", "ERROR") as logs:
            r.handle("안녕", "m_2")
        self.assertNotIn(PAINTING, "".join(logs.output))


class SessionTest(unittest.TestCase):
    def test_요즘_그림_그리는_게_재밌어_프로필에_그림(self):
        # 이슈 #23 완료 조건을 세션 전체로: 말하고 → 10분 지나 대화가 끝나면 → B에 '그림'
        clock = Clock(NOW)
        r, made = router(clock)
        s = CompanionSession(user_id="u_123", router=r, chat=FakeChat(), log=ConversationLog("u_123"), users=FakeUsers(), clock=clock)
        self.assertEqual(s.handle(PAINTING, "m_1").text, "그러셨군요.")  # 대화 중에는 "기억해 둘게요"라고 하지 않음
        clock.advance(minutes=10)
        s.flush()
        body = made[0].api.bodies[0]
        self.assertEqual(body["interests"][0]["name"], "그림")
        self.assertEqual(body["interests"][0]["source"]["conversation_id"], "c_1")


if __name__ == "__main__":
    unittest.main()
