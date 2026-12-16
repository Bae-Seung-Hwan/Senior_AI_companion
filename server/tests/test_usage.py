import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from companion.clock import KST
from companion.conversation import SAFETY, TODOS, USAGE, Turn, TurnRouter
from companion.usage import speech
from companion.usage.b_client import (
    ALLOWED,
    LIMITED,
    RECORDED,
    REJECTED,
    UNAVAILABLE,
    UNKNOWN,
    USER_NOT_FOUND,
    UsageApi,
    UsageResult,
)
from companion.usage.gate import CLOSED, NO_ACCOUNT, OPEN, UsageGate
from companion.usage.queue import RecordQueue

from tests.test_b_client import StubB, error

NOW = dt.datetime(2026, 11, 27, 10, 15, 3, tzinfo=KST)

USAGE_BODY = {"user_id": "u_123", "date": "2026-11-27", "limit": 10, "used": 3, "remaining": 7, "allowed": True,
              "resets_at": "2026-11-28T00:00:00+09:00"}
LIMIT_BODY = {**USAGE_BODY, "used": 10, "remaining": 0, "allowed": False}


class Clock:
    def __init__(self, at=NOW):
        self.at = at

    def __call__(self):
        return self.at

    def advance(self, **kw):
        self.at += dt.timedelta(**kw)


class UsageApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = StubB(path="/usage", prefix=True)

    @classmethod
    def tearDownClass(cls):
        cls.b.server.shutdown()

    def setUp(self):
        self.b.responses.clear()
        self.b.received.clear()
        self.b.requests.clear()
        self.api = UsageApi(self.b.url, retry_delays=(0, 0), sleep=lambda s: None)

    def test_6_1_확인(self):
        self.b.responses += [(200, USAGE_BODY), (200, LIMIT_BODY)]
        self.assertEqual(self.api.today("u_123").status, ALLOWED)
        result = self.api.today("u_123")
        self.assertEqual((result.status, result.resets_at), (LIMITED, "2026-11-28T00:00:00+09:00"))
        self.assertEqual(self.b.requests[0], ("GET", "/usage/u_123/today"))

    def test_6_1이_실패하면_재시도하지_않고_허용(self):
        self.b.responses += [(503, {})]
        self.assertEqual(self.api.today("u_123").status, UNKNOWN)
        self.assertEqual(len(self.b.requests), 1)  # 어르신이 기다리므로 재시도하지 않음

    def test_6_1_형식이_이상하면_허용(self):
        self.b.responses += [(200, {"allowed": "yes"}), (400, error("INVALID_REQUEST"))]
        self.assertEqual(self.api.today("u_123").status, UNKNOWN)
        self.assertEqual(self.api.today("u_123").status, UNKNOWN)

    def test_사용자_없음(self):
        self.b.responses += [(404, error("USER_NOT_FOUND")), (404, error("USER_NOT_FOUND"))]
        self.assertEqual(self.api.today("u_x").status, USER_NOT_FOUND)
        self.assertEqual(self.api.record({"request_id": "r"}).status, USER_NOT_FOUND)

    def test_6_2_기록(self):
        self.b.responses += [(201, USAGE_BODY), (200, USAGE_BODY), (400, error("INVALID_REQUEST"))]
        self.assertEqual(self.api.record({"request_id": "r"}).status, RECORDED)
        self.assertEqual(self.api.record({"request_id": "r"}).status, RECORDED)  # 같은 request_id 재요청
        self.assertEqual(self.api.record({}).status, REJECTED)
        self.assertEqual(self.b.requests[0], ("POST", "/usage/conversations"))

    def test_대화_턴_안에서는_한_번만_시도(self):
        self.b.responses += [(503, {}), (503, {}), (503, {}), (201, USAGE_BODY)]
        self.assertEqual(self.api.record({"request_id": "r"}, quick=True).status, UNAVAILABLE)
        self.assertEqual(len(self.b.requests), 1)
        self.assertEqual(self.api.record({"request_id": "r"}).status, RECORDED)  # 큐에서는 공통 규칙대로 재시도
        self.assertEqual(self.b.received[1:], [{"request_id": "r"}] * 3)


class RetryLaterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = StubB(path="/usage", prefix=True)

    @classmethod
    def tearDownClass(cls):
        cls.b.server.shutdown()

    def test_408_429는_나중에_다시(self):
        api = UsageApi(self.b.url, retry_delays=(), sleep=lambda s: None)
        for status in (429, 408):
            self.b.responses.append((status, error("TOO_MANY")))
            self.assertEqual(api.record({"request_id": "r"}).status, UNAVAILABLE, status)
        self.b.responses.append((400, error("INVALID_REQUEST")))
        self.assertEqual(api.record({"request_id": "r"}).status, REJECTED)


class FakeUsageApi:
    def __init__(self, today=(), record=()):
        self.today_results = list(today)
        self.record_results = list(record)
        self.checked, self.recorded = [], []

    def today(self, user_id):
        self.checked.append(user_id)
        return self.today_results.pop(0) if self.today_results else UsageResult(ALLOWED, body=USAGE_BODY)

    def record(self, body, *, quick=False):
        self.recorded.append((body, quick))
        return self.record_results.pop(0) if self.record_results else UsageResult(RECORDED, body=USAGE_BODY)


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "q" / "usage_queue.json"
        self.clock = Clock()

    def tearDown(self):
        self.tmp.cleanup()

    def test_껐다_켜도_남고_같은_request_id는_한_번만(self):
        q = RecordQueue(self.path, clock=self.clock)
        q.add({"request_id": "r1", "conversation_id": "c_1"})
        q.add({"request_id": "r1", "conversation_id": "c_1"})
        self.assertEqual(len(RecordQueue(self.path, clock=self.clock)), 1)

    def test_보내면_빠지고_안_되면_남음(self):
        q = RecordQueue(self.path, clock=self.clock)
        for rid in ("r1", "r2", "r3"):
            q.add({"request_id": rid})
        api = FakeUsageApi(record=[UsageResult(RECORDED), UsageResult(UNAVAILABLE), UsageResult(REJECTED)])
        self.assertEqual(q.flush(api), 1)
        self.assertEqual([b["request_id"] for b, quick in api.recorded], ["r1", "r2", "r3"])
        self.assertFalse(any(quick for _, quick in api.recorded))  # 공통 규칙대로 재시도하는 쪽
        self.assertEqual([i["body"]["request_id"] for i in RecordQueue(self.path, clock=self.clock).items], ["r2"])

    def test_24시간이_지나면_버림(self):
        q = RecordQueue(self.path, clock=self.clock)
        q.add({"request_id": "r1"})
        self.clock.advance(hours=25)
        api = FakeUsageApi()
        self.assertEqual(q.flush(api), 0)
        self.assertEqual(api.recorded, [])

    def test_깨진_파일이면_비우고_시작(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(len(RecordQueue(self.path, clock=self.clock)), 0)


def gate(api=None, clock=None, queue=None):
    ids = iter(f"c_{i}" for i in range(1, 100))
    rids = iter(f"rid-{i}" for i in range(1, 100))
    clock = clock or Clock()
    return UsageGate(user_id="u_123", api=api or FakeUsageApi(), queue=queue or RecordQueue(clock=clock),
                     clock=clock, new_conversation_id=lambda: next(ids), new_request_id=lambda: next(rids))


class GateTest(unittest.TestCase):
    def test_10분_넘게_말이_없으면_새_대화(self):
        clock = Clock()
        g = gate(clock=clock)
        conv, new = g.next_turn()
        self.assertEqual((conv.conversation_id, new), ("c_1", True))
        clock.advance(minutes=9, seconds=59)
        self.assertEqual(g.next_turn(), (conv, False))
        clock.advance(minutes=9, seconds=59)  # 마지막 말에서 다시 10분이 안 됨
        self.assertFalse(g.next_turn()[1])
        clock.advance(minutes=10)
        conv2, new = g.next_turn()
        self.assertEqual((conv2.conversation_id, new), ("c_2", True))

    def test_허용되면_대화마다_한_번_기록(self):
        api = FakeUsageApi()
        g = gate(api)
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), OPEN)
        self.assertEqual(g.admit(conv), OPEN)
        self.assertEqual((len(api.checked), len(api.recorded)), (1, 1))
        body, quick = api.recorded[0]
        self.assertEqual(body, {"request_id": "rid-1", "user_id": "u_123", "conversation_id": "c_1",
                                "started_at": "2026-11-27T10:15:03+09:00"})
        self.assertTrue(quick)

    def test_한도를_다_쓰면_마무리하고_기록하지_않음(self):
        api = FakeUsageApi(today=[UsageResult(LIMITED, body=LIMIT_BODY)])
        g = gate(api)
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), CLOSED)
        self.assertEqual(api.recorded, [])  # 마무리 인사는 세지 않음

    def test_B가_안_되면_허용하고_기록은_큐로(self):
        api = FakeUsageApi(today=[UsageResult(UNKNOWN)], record=[UsageResult(UNAVAILABLE)])
        g = gate(api)
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), OPEN)
        self.assertEqual(len(g.queue), 1)
        self.assertEqual(g.flush(), 0)  # B가 살아나면 같은 request_id로
        self.assertEqual([b["request_id"] for b, _ in api.recorded], ["rid-1", "rid-1"])

    def test_사용자_없음(self):
        api = FakeUsageApi(today=[UsageResult(USER_NOT_FOUND)])
        g = gate(api)
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), NO_ACCOUNT)
        self.assertEqual(api.recorded, [])

    def test_자정이_지나면_다시_확인(self):
        clock = Clock(dt.datetime(2026, 11, 27, 23, 58, tzinfo=KST))
        api = FakeUsageApi(today=[UsageResult(LIMITED, body=LIMIT_BODY)])
        g = gate(api, clock)
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), CLOSED)
        clock.advance(minutes=3)  # 00:01, 같은 대화
        conv2, new = g.next_turn()
        self.assertFalse(new)
        self.assertEqual(g.admit(conv2), OPEN)
        self.assertEqual(len(api.checked), 2)


class GateReviewTest(unittest.TestCase):
    """#78 자체 리뷰: 자정 뒤 기록 날짜, 6-2의 404, 거절은 큐에 넣지 않음, resets_at 시간대."""

    def test_자정_뒤_다시_열면_새_날의_대화로_기록(self):
        clock = Clock(dt.datetime(2026, 11, 27, 23, 55, tzinfo=KST))
        api = FakeUsageApi(today=[UsageResult(LIMITED, body=LIMIT_BODY)])
        g = gate(api, clock)
        conv, _ = g.next_turn()
        g.admit(conv)
        clock.advance(minutes=8)  # 00:03
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), OPEN)
        body, _ = api.recorded[0]
        self.assertEqual(body["started_at"], "2026-11-28T00:03:00+09:00")  # 어제 23:55가 아님
        self.assertEqual(body["request_id"], "rid-2")

    def test_6_1을_몰라도_6_2가_사용자_없음이면_시작하지_않음(self):
        api = FakeUsageApi(today=[UsageResult(UNKNOWN)], record=[UsageResult(USER_NOT_FOUND)])
        g = gate(api)
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), NO_ACCOUNT)
        self.assertEqual(len(g.queue), 0)

    def test_거절된_기록은_큐에_넣지_않음(self):
        api = FakeUsageApi(record=[UsageResult(REJECTED, error_code="INVALID_REQUEST")])
        g = gate(api)
        conv, _ = g.next_turn()
        self.assertEqual(g.admit(conv), OPEN)
        self.assertEqual(len(g.queue), 0)

    def test_resets_at_시간대가_없거나_없으면(self):
        clock = Clock(dt.datetime(2026, 11, 27, 23, 58, tzinfo=KST))
        for resets_at in ("2026-11-28T00:00:00", None, "이상한 값"):
            api = FakeUsageApi(today=[UsageResult(LIMITED, body={**LIMIT_BODY, "resets_at": resets_at})])
            g = gate(api, Clock(clock.at))
            conv, _ = g.next_turn()
            g.admit(conv)
            self.assertEqual(conv.reopen_at, dt.datetime(2026, 11, 28, tzinfo=KST), resets_at)


class FakeSafety:
    def __init__(self, replies=None):
        self.replies = dict(replies or {})
        self.action = None
        self.expired = self.flushed = 0

    def handle(self, text, message_id=None):
        reply = self.replies.get(text)
        if isinstance(reply, tuple):
            reply, self.action = reply
        return reply

    def expire(self):
        self.expired += 1

    def warning(self):
        return None

    unsent = 0  # flush()가 돌려줄 "아직 못 보낸 알림 수"

    def flush(self):
        self.flushed += 1
        return self.unsent


class FakeTodos:
    def __init__(self, replies=None):
        self.replies = dict(replies or {})
        self.seen = []
        self.overheard = []

    def handle(self, text, message_id=None):
        self.seen.append(text)
        return self.replies.get(text)

    def overhear(self, text):
        self.overheard.append(text)

    closed = None

    def card(self):
        return None


SCAM = "아들이 급하게 돈 보내 달래"


def router(api=None, clock=None, safety_replies=None, todo_replies=None, run_later=lambda job: job()):
    made = {"safety": [], "todos": []}

    def make_safety(cid):
        s = FakeSafety(safety_replies)
        made["safety"].append((cid, s))
        return s

    def make_todos(cid):
        t = FakeTodos(todo_replies)
        made["todos"].append((cid, t))
        return t

    g = gate(api, clock)
    return TurnRouter(usage=g, make_safety=make_safety, make_todos=make_todos, run_later=run_later), g, made


class RouterTest(unittest.TestCase):
    def test_허용되면_할_일_그다음_일반_대화(self):
        r, _, _ = router(todo_replies={"내일 치과 가": "내일 치과, 등록해 드릴까요?"})
        self.assertEqual(r.handle("내일 치과 가"), Turn("내일 치과, 등록해 드릴까요?", TODOS, "c_1"))
        turn = r.handle("날씨 좋네")
        self.assertEqual((turn.reply, turn.handled_by), (None, None))  # 일반 대화가 답함

    def test_한도를_다_쓰면_따뜻하게_마무리_숫자는_말하지_않음(self):
        api = FakeUsageApi(today=[UsageResult(LIMITED, body=LIMIT_BODY)])
        r, _, made = router(api)
        first = r.handle("오늘 손주 왔어")
        self.assertEqual((first.reply, first.handled_by), (speech.closing(), USAGE))
        self.assertFalse(any(ch.isdigit() for ch in first.reply))
        self.assertEqual(r.handle("근데 있잖아").reply, speech.closing_again())
        self.assertEqual(made["todos"][0][1].seen, [])  # 할 일·일반 대화로 넘기지 않음
        self.assertEqual(made["todos"][0][1].overheard, ["오늘 손주 왔어", "근데 있잖아"])

    def test_한도를_다_써도_사기_응급_감지는_동작(self):
        api = FakeUsageApi(today=[UsageResult(LIMITED, body=LIMIT_BODY)])
        r, _, _ = router(api, safety_replies={SCAM: "잠깐만요. 가족이라며…"})
        r.handle("오늘 손주 왔어")
        turn = r.handle(SCAM)
        self.assertEqual((turn.reply, turn.handled_by), ("잠깐만요. 가족이라며…", SAFETY))

    def test_안전_감지가_받은_말은_횟수에_세지_않음(self):
        api = FakeUsageApi()
        r, _, _ = router(api, safety_replies={"넘어져서 못 일어나겠어": ("많이 다치셨어요?…", "call_119")})
        turn = r.handle("넘어져서 못 일어나겠어")
        self.assertEqual((turn.handled_by, turn.action), (SAFETY, "call_119"))
        self.assertEqual((api.checked, api.recorded), ([], []))  # 확인·기록 안 함
        r.handle("손주가 왔어")                                  # 안전 감지가 안 받은 첫 마디에서 확인·기록
        self.assertEqual((len(api.checked), len(api.recorded)), (1, 1))

    def test_안전_감지가_받은_말도_할_일_흐름의_바로_앞_말이_됨(self):
        # 문지기(#94)가 몇 마디 전의 "다음 주에"를 바로 앞 말로 보지 않게
        r, _, made = router(safety_replies={SCAM: "잠깐만요."})
        r.handle("손주가 다음 주에 시험이래요")
        r.handle(SCAM)
        todos = made["todos"][0][1]
        self.assertEqual((todos.seen, todos.overheard), (["손주가 다음 주에 시험이래요"], [SCAM]))

    def test_전화_요청은_한_번만_넘김(self):
        r, _, _ = router(safety_replies={"119 불러 줘": ("119에 연결해 드릴게요.", "call_119")})
        self.assertEqual(r.handle("119 불러 줘").action, "call_119")
        self.assertIsNone(r.handle("고마워").action)

    def test_새_대화면_흐름을_새로_만들고_앞_경고는_무응답으로(self):
        clock = Clock()
        r, _, made = router(clock=clock)
        r.handle("안녕")
        clock.advance(minutes=11)
        turn = r.handle("또 왔어")
        self.assertEqual(turn.conversation_id, "c_2")
        self.assertEqual([cid for cid, _ in made["safety"]], ["c_1", "c_2"])
        first = made["safety"][0][1]
        self.assertEqual((first.expired, first.flushed), (1, 1))

    def test_사용자_없음(self):
        api = FakeUsageApi(today=[UsageResult(USER_NOT_FOUND)])
        r, _, _ = router(api)
        self.assertEqual(r.handle("안녕").reply, speech.unavailable_account())

    def test_앞_대화_마무리는_새_대화를_기다리게_하지_않음(self):
        clock, jobs = Clock(), []
        r, _, made = router(clock=clock, run_later=jobs.append, safety_replies={SCAM: "잠깐만요."})
        r.handle("안녕")
        clock.advance(minutes=11)
        self.assertEqual(r.handle(SCAM).reply, "잠깐만요.")  # 새 대화의 안전 감지가 먼저
        first = made["safety"][0][1]
        self.assertEqual((first.expired, first.flushed, len(jobs)), (0, 0, 1))  # 아직 B를 부르지 않음
        jobs[0]()
        self.assertEqual((first.expired, first.flushed), (1, 1))

    def test_못_보낸_긴급_알림은_버리지_않고_다시_보냄(self):
        clock = Clock()
        r, _, made = router(clock=clock)
        r.handle("안녕")
        made["safety"][0][1].unsent = 1  # B 장애로 4-1을 못 보냄
        clock.advance(minutes=11)
        r.handle("또 왔어")
        first = made["safety"][0][1]
        self.assertEqual(r.retired, [first])
        self.assertEqual(r.flush(), 1)  # 아직 B 장애
        first.unsent = 0
        self.assertEqual(r.flush(), 0)
        self.assertEqual((r.retired, first.flushed), ([], 3))


class QueueSaveFailureTest(unittest.TestCase):
    def test_큐_파일을_못_써도_대화는_계속(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = RecordQueue(Path(tmp) / "q.json")

            def fail():
                raise PermissionError("잠김")

            q._save = fail
            with self.assertLogs("companion.usage.queue", "WARNING"):
                q.add({"request_id": "r1"})
            self.assertEqual(len(q), 1)


class QueueFileTest(unittest.TestCase):
    def test_원문이_없음(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "q.json"
            q = RecordQueue(path)
            q.add({"request_id": "r", "user_id": "u_1", "conversation_id": "c_1",
                   "started_at": "2026-11-27T10:00:00+09:00"})
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(set(saved[0]["body"]), {"request_id", "user_id", "conversation_id", "started_at"})

    def test_손상된_항목은_버리고_시작(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "q.json"
            good = {"body": {"request_id": "r1"}, "queued_at": "2026-11-27T10:00:00+09:00"}
            path.write_text(json.dumps([good, {"body": {"request_id": "r2"}}, {"body": {}, "queued_at": "어제"}, 3]),
                            encoding="utf-8")
            self.assertEqual(len(RecordQueue(path)), 1)
            path.write_text(json.dumps({"body": {}}), encoding="utf-8")
            self.assertEqual(len(RecordQueue(path)), 0)


if __name__ == "__main__":
    unittest.main()
