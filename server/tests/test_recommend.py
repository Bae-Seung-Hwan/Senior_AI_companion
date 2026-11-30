import datetime as dt
import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

from companion.api_server import Sessions, make_handler
from companion.chat.store import AI, SENIOR, ConversationLog
from companion.clock import KST
from companion.recommend import speech
from companion.recommend.b_client import (
    FOUND,
    UNAVAILABLE,
    USER_NOT_FOUND,
    Meetup,
    MeetupApi,
    MeetupResult,
)
from companion.recommend.engine import INTEREST, Recommender
from companion.recommend.ideas import (
    IDEA_SCHEMA,
    ClaudeIdeaMaker,
    Idea,
    IdeaError,
    build_user_message,
    to_ideas,
)

from tests.test_b_client import StubB, error
from tests.test_safety import FakeMessages, reply

NOW = dt.datetime(2026, 12, 1, 10, 0, tzinfo=KST)  # 화요일
TODAY = NOW.date()
KNEE = "요즘 무릎이 아파서 계단 오르기가 힘들어"

POOL = {"meetup_id": "mt_16", "title": "물속에서 천천히 걷기", "hobby": "수중 걷기", "place_name": "역삼문화센터 수영장",
        "region_name": "서울 강남구 역삼1동", "starts_at": "2026-12-06T10:00:00+09:00", "capacity": 6,
        "joined_count": 2, "match_reason": "대화에서 나온 활동: 수중 걷기"}
CALLIGRAPHY = {**POOL, "meetup_id": "mt_15", "title": "붓글씨 함께 써요", "hobby": "서예",
               "place_name": "역삼도서관 1층 문화교실", "starts_at": "2026-12-08T14:00:00+09:00", "capacity": 10,
               "joined_count": 3, "match_reason": "관심사: 서예"}
BADUK = {**POOL, "meetup_id": "mt_17", "title": "복지관 바둑 한 판", "hobby": "바둑", "place_name": "역삼노인복지관 2층",
         "starts_at": "2026-12-04T15:00:00+09:00", "capacity": 6, "joined_count": 1, "match_reason": "관심사: 바둑"}


def meetup(raw):
    return Meetup.from_api(raw)


class MeetupTest(unittest.TestCase):
    def test_명세_5_모임(self):
        m = meetup(POOL)
        self.assertEqual((m.meetup_id, m.seats_left, m.starts_at.hour), ("mt_16", 4, 10))
        self.assertNotIn("match_reason", m.to_dict())  # 그대로 읽지 않음 (명세 5)

    def test_소리_내어_읽을_값이_이상하면_쓰지_않음(self):
        for bad in ({**POOL, "starts_at": "내일"}, {**POOL, "place_name": " "}, {**POOL, "meetup_id": "m_16"},
                    {**POOL, "joined_count": 6}, {**POOL, "capacity": True}, {**POOL, "title": None}, "mt_16"):
            self.assertIsNone(meetup(bad), bad)

    def test_모임_안내(self):
        self.assertEqual(speech.meetup_line(meetup(POOL), TODAY),
                         "12월 6일 일요일 오전 10시에 역삼문화센터 수영장에서 '물속에서 천천히 걷기' 모임이 있대요. "
                         "자리가 4개 남았어요.")
        self.assertTrue(speech.meetup_line(meetup({**POOL, "starts_at": "2026-12-02T14:30:00+09:00"}), TODAY)
                        .startswith("내일 오후 2시 반에"))

    def test_건강_효과_표현(self):
        for text in ("무릎 치료에 좋아요.", "통증이 줄어들 거예요.", "관절이 좋아져요.", "건강해지실 거예요."):
            self.assertTrue(speech.health_claims(text), text)
        self.assertEqual(speech.health_claims("물속에서 천천히 걷는 활동이에요. 한번 해 보시는 건 어떠세요?"), [])


class MeetupApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = StubB(path="/meetups/recommendations", prefix=True)

    @classmethod
    def tearDownClass(cls):
        cls.b.server.shutdown()

    def setUp(self):
        self.b.responses.clear()
        self.b.requests.clear()
        self.api = MeetupApi(self.b.url)

    def test_조회(self):
        self.b.responses.append((200, {"user_id": "u_123", "meetups": [POOL, {**POOL, "starts_at": "x"}],
                                       "empty_reason": None}))
        result = self.api.recommendations("u_123", hobby="수중 걷기", limit=1)
        self.assertEqual((result.status, [m.meetup_id for m in result.meetups]), (FOUND, ["mt_16"]))
        self.assertEqual(self.b.requests[0],
                         ("GET", "/meetups/recommendations?user_id=u_123&limit=1&hobby=%EC%88%98%EC%A4%91+%EA%B1%B7%EA%B8%B0"))

    def test_없으면_이유(self):
        self.b.responses.append((200, {"user_id": "u_123", "meetups": [], "empty_reason": "no_region"}))
        self.assertEqual(self.api.recommendations("u_123").empty_reason, "no_region")
        self.assertEqual(self.b.requests[0], ("GET", "/meetups/recommendations?user_id=u_123&limit=3"))

    def test_오류는_재시도하지_않음(self):
        self.b.responses += [(404, error("USER_NOT_FOUND")), (503, {}), (400, error("INVALID_REQUEST"))]
        self.assertEqual(self.api.recommendations("u_x").status, USER_NOT_FOUND)
        self.assertEqual(self.api.recommendations("u_123").status, UNAVAILABLE)
        with self.assertLogs("companion.recommend.b_client", "WARNING"):
            self.assertEqual(self.api.recommendations("u_123").status, UNAVAILABLE)
        self.assertEqual(len(self.b.requests), 3)  # 503도 재시도하지 않음 (명세 5: 2초, 재시도 없음)


def maker(*responses):
    messages = FakeMessages(*responses)
    return ClaudeIdeaMaker(client=SimpleNamespace(messages=messages), api_errors=(ConnectionError,)), messages


def idea_json(activity="수중 걷기", kind="health", say="물속에서 천천히 걷는 활동이에요. 한번 해 보시는 건 어떠세요?",
              hobby="수중 걷기"):
    return {"activity": activity, "kind": kind, "say": say, "meetup_hobby": hobby}


class IdeaTest(unittest.TestCase):
    def test_요청_형식(self):
        m, messages = maker(reply({"ideas": [idea_json()]}))
        lines = [(TODAY - dt.timedelta(days=1), "손주가 왔다 갔어"), (TODAY, KNEE + "\n그래도 괜찮아")]
        self.assertEqual(m.ideas(lines, TODAY), [Idea("수중 걷기", "health", idea_json()["say"], "수중 걷기")])
        call = messages.calls[0]
        self.assertEqual(call["model"], "claude-haiku-5-5")
        self.assertEqual(call["output_config"], {"effort": "medium",
                                                 "format": {"type": "json_schema", "schema": IDEA_SCHEMA}})
        self.assertEqual(call["messages"][0]["content"], "\n".join([
            "오늘: 2026-12-01 (화요일)",
            "최근 며칠 어르신이 한 말 (오래된 것부터):",
            "- [11/30] 손주가 왔다 갔어",
            f"- [12/1] {KNEE} 그래도 괜찮아",  # 한 말 안의 줄바꿈은 띄어쓰기로
        ]))

    def test_날씨와_대화_없음(self):
        self.assertEqual(build_user_message([], TODAY, "맑음, 영하 3도"),
                         "오늘: 2026-12-01 (화요일)\n오늘 날씨: 맑음, 영하 3도\n최근 대화가 없습니다.")

    def test_쓸_수_없는_항목은_뺌(self):
        raw = [idea_json("  산책 ", "daily", "가볍게 걸어 보시는 건 어떠세요?", ""), idea_json("", say="x"),
               idea_json("산책"), idea_json("가" * 21), idea_json("노래교실", "weird", "", "노래교실"),
               idea_json("노래교실", "unknown", "노래 부르는 모임이에요.", "노" * 21), "산책",
               idea_json("바둑", "hobby", "바둑 한 판 어떠세요?", "바둑"), idea_json("서예")]
        ideas = to_ideas(raw)
        self.assertEqual([(i.activity, i.kind, i.meetup_hobby) for i in ideas],
                         [("산책", "daily", None), ("노래교실", "daily", None), ("바둑", "hobby", "바둑")])

    def test_API_오류와_쓸_수_없는_답(self):
        m, _ = maker(ConnectionError("x"), reply("{", stop_reason="max_tokens"))
        with self.assertRaises(IdeaError):
            m.ideas([], TODAY)
        self.assertEqual(m.ideas([], TODAY), [])


class FakeIdeas:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def ideas(self, lines, today, weather=None):
        self.calls.append((list(lines), today, weather))
        result = self.results.pop(0) if self.results else []
        if isinstance(result, Exception):
            raise result
        return result


class FakeMeetups:
    """hobby → 모임 목록. None은 저장된 관심사로 찾은 것."""

    def __init__(self, by_hobby=None, status=FOUND):
        self.by_hobby = by_hobby or {}
        self.status = status
        self.calls = []

    def recommendations(self, user_id, *, hobby=None, limit=3):
        self.calls.append((hobby, limit))
        if self.status != FOUND:
            return MeetupResult(self.status)
        found = [meetup(r) for r in self.by_hobby.get(hobby, [])]
        return MeetupResult(FOUND, found[:limit], None if found else "no_match")


IDEA_POOL = Idea("수중 걷기", "health", "물속에서 천천히 걷는 활동이에요. 한번 해 보시는 건 어떠세요?", "수중 걷기")
IDEA_WALK = Idea("산책", "daily", "날이 좋으면 동네를 가볍게 걸어 보시는 건 어떠세요?", None)
IDEA_SONG = Idea("노래교실", "mood", "사람들과 노래 부르는 시간이 즐거우실 거예요.", "노래교실")


def recommender(ideas=None, meetups=None, lines=((SENIOR, KNEE),)):
    log = ConversationLog("u_123")
    for i, (speaker, text) in enumerate(lines):
        log.record(conversation_id="c_1", started_at=NOW, speaker=speaker, text=text, at=NOW + dt.timedelta(seconds=i))
    return Recommender(user_id="u_123", log=log, ideas=ideas or FakeIdeas(), meetups=meetups or FakeMeetups(),
                       clock=lambda: NOW)


class RecommenderTest(unittest.TestCase):
    def test_무릎이_아프다는_대화에_맞는_추천_2_3개(self):
        # 이슈 #33 완료 조건: 테스트 대화에 맞는 추천 2~3개 ("요즘 무릎이 아파" → 수중 걷기)
        meetups = FakeMeetups({"수중 걷기": [POOL], None: [CALLIGRAPHY]})
        r = recommender(FakeIdeas([IDEA_POOL, IDEA_WALK]), meetups)
        recs = r.recommend()
        self.assertEqual([(x.activity, x.kind) for x in recs], [("수중 걷기", "health"), ("산책", "daily"),
                                                                 ("서예", INTEREST)])
        pool = recs[0]
        self.assertEqual(pool.meetup.meetup_id, "mt_16")
        self.assertEqual(pool.speech, f"{IDEA_POOL.say} {speech.meetup_line(meetup(POOL), TODAY)} {speech.MONEY_NOTICE}")
        self.assertIsNone(recs[1].meetup)  # 혼자 하는 활동은 모임을 찾지 않음
        self.assertEqual((recs[2].say, recs[2].notice), ("좋아하시는 서예 모임이 근처에 있어요.", None))
        self.assertEqual(meetups.calls, [("수중 걷기", 1), (None, 3)])  # 건강 상태는 쿼리에 넣지 않음

    def test_최근_며칠_어르신의_말만_넘김(self):
        ideas = FakeIdeas([IDEA_WALK, IDEA_SONG])
        r = recommender(ideas, lines=((SENIOR, KNEE), (AI, "많이 불편하시겠어요."), (SENIOR, "그래도 걸어야지")))
        r.recommend(weather="맑음")
        self.assertEqual(ideas.calls, [([(TODAY, KNEE), (TODAY, "그래도 걸어야지")], TODAY, "맑음")])

    def test_돈_이야기_안내는_처음_한_번(self):
        meetups = FakeMeetups({"수중 걷기": [POOL]})
        r = recommender(FakeIdeas([IDEA_POOL, IDEA_WALK]), meetups)
        self.assertEqual(r.recommend()[0].notice, speech.MONEY_NOTICE)
        self.assertIsNone(r.recommend()[0].notice)

    def test_건강_효과나_진단_말이_있는_추천은_뺌(self):
        bad = [Idea("수중 걷기", "health", "무릎 치료에 좋아요.", "수중 걷기"),
               Idea("산책", "health", "치매 예방에 산책이 좋대요.", None)]
        r = recommender(FakeIdeas(bad + [IDEA_SONG]), FakeMeetups())
        with self.assertLogs("companion.recommend.engine", "WARNING") as logs:
            recs = r.recommend()
        self.assertEqual([x.activity for x in recs], ["노래교실"])
        self.assertNotIn("무릎", "".join(logs.output))  # 원문은 남기지 않음

    def test_같은_모임을_두_번_붙이지_않음(self):
        meetups = FakeMeetups({"바둑": [BADUK], "노래교실": [BADUK], None: [BADUK, CALLIGRAPHY]})
        baduk = Idea("바둑", "hobby", "바둑 한 판 어떠세요?", "바둑")
        recs = recommender(FakeIdeas([baduk, IDEA_SONG]), meetups).recommend()
        self.assertEqual([(x.activity, x.meetup and x.meetup.meetup_id) for x in recs],
                         [("바둑", "mt_17"), ("노래교실", None), ("서예", "mt_15")])

    def test_B가_안_되면_모임_없이_활동만_더_묻지_않음(self):
        meetups = FakeMeetups(status=UNAVAILABLE)
        recs = recommender(FakeIdeas([IDEA_POOL, IDEA_SONG]), meetups).recommend()
        self.assertEqual([(x.activity, x.meetup) for x in recs], [("수중 걷기", None), ("노래교실", None)])
        self.assertEqual(len(meetups.calls), 1)  # 2초씩 더 기다리지 않음

    def test_B에_사용자가_없으면_추천하지_않음(self):
        with self.assertLogs("companion.recommend.engine", "ERROR"):
            self.assertEqual(recommender(FakeIdeas([IDEA_POOL]), FakeMeetups(status=USER_NOT_FOUND)).recommend(), [])

    def test_활동을_못_만들면_관심사_모임만(self):
        meetups = FakeMeetups({None: [CALLIGRAPHY, BADUK]})
        recs = recommender(FakeIdeas(IdeaError("x")), meetups).recommend()
        self.assertEqual([x.activity for x in recs], ["서예", "바둑"])

    def test_새로_말하기_전에는_활동을_다시_만들지_않음(self):
        ideas = FakeIdeas([IDEA_WALK], [IDEA_SONG])
        r = recommender(ideas)
        r.recommend()
        r.recommend()
        self.assertEqual(len(ideas.calls), 1)
        r.log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="노래 부르고 싶다", at=NOW)
        self.assertEqual(r.recommend()[0].activity, "노래교실")
        self.assertEqual(len(ideas.calls), 2)

    def test_지난_모임은_붙이지_않음(self):
        past = {**POOL, "starts_at": "2026-11-30T10:00:00+09:00"}
        recs = recommender(FakeIdeas([IDEA_POOL]), FakeMeetups({"수중 걷기": [past]})).recommend()
        self.assertIsNone(recs[0].meetup)


class StoreTest(unittest.TestCase):
    def test_최근_며칠_어르신의_말(self):
        log = ConversationLog("u_123")
        for days, text in ((3, "나흘 전"), (2, "그저께"), (0, "오늘")):
            at = NOW - dt.timedelta(days=days)
            log.record(conversation_id=f"c_{days}", started_at=at, speaker=SENIOR, text=text, at=at)
            log.record(conversation_id=f"c_{days}", started_at=at, speaker=AI, text="네", at=at)
        self.assertEqual(log.recent_senior(TODAY, days=3), [(TODAY - dt.timedelta(days=2), "그저께"), (TODAY, "오늘")])
        self.assertEqual(log.recent_senior(TODAY, days=3, limit=1), [(TODAY, "오늘")])


class ApiTest(unittest.TestCase):
    def test_홈_카드용_추천(self):
        recs = recommender(FakeIdeas([IDEA_POOL, IDEA_WALK]), FakeMeetups({"수중 걷기": [POOL]}))
        session = SimpleNamespace(recommend=recs.recommend)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Sessions(lambda uid: session)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with urllib.request.urlopen(f"{url}/recommendations?user_id=u_123") as r:
                body = json.loads(r.read())
            first = body["recommendations"][0]
            self.assertEqual((first["activity"], first["meetup"]["meetup_id"], first["notice"]),
                             ("수중 걷기", "mt_16", speech.MONEY_NOTICE))
            self.assertEqual(len(body["recommendations"]), 2)
            for bad in ("/recommendations", "/recommendations?user_id=123", "/recommendations?user_id=u_1%0A"):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(url + bad)
                self.assertEqual(caught.exception.code, 400, bad)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(url + "/x")
            self.assertEqual(caught.exception.code, 404)
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
