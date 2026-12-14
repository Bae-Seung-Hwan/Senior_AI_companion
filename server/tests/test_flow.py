import datetime as dt
import unittest
from dataclasses import replace

from companion.todos.b_client import (
    CREATED,
    DUPLICATE,
    REJECTED,
    UNAVAILABLE,
    RegisterResult,
)
from companion.todos.extract import ExtractionError
from companion.todos.flow import KST, TodoConversation
from companion.todos.models import Repeat, TodoDraft

NOW = dt.datetime(2026, 11, 24, 10, 0, tzinfo=KST)

DENTIST = TodoDraft("appointment", "치과 예약", "내일 오후 세 시 반에 치과 예약 있어요",
                    date=dt.date(2026, 11, 25), time=dt.time(15, 30), message_id="m_1")
PILL = TodoDraft("medication", "혈압약", "혈압약은 매일 아침 먹어야 해요",
                 time_hint="morning", repeat=Repeat("daily"), message_id="m_1")
BANK = TodoDraft("task", "은행 가기", "모레 은행 가야 해", date=dt.date(2026, 11, 26), message_id="m_1")


class FakeExtractor:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []
        self.recents = []

    def extract(self, text, today, *, message_id=None, recent=()):
        self.calls.append(text)
        self.recents.append(recent)
        result = self.results.pop(0) if self.results else []
        if isinstance(result, Exception):
            raise result
        return result


class FakeApi:
    def __init__(self, *results):
        self.results = list(results)
        self.bodies = []

    def register(self, body):
        self.bodies.append(body)
        if self.results:
            return self.results.pop(0)
        return RegisterResult(CREATED, todo={"todo_id": "t_001", "title": body["title"],
                                             "next_at": "2026-11-25T15:30:00+09:00", "reminder": True})


def conversation(extractor, api=None):
    ids = iter(f"rid-{i}" for i in range(1, 100))
    return TodoConversation(user_id="u_123", conversation_id="c_456", extractor=extractor,
                            api=api or FakeApi(), clock=lambda: NOW, new_request_id=lambda: next(ids))


class FlowTest(unittest.TestCase):
    def test_다른_흐름이_답한_말도_바로_앞_말로_넘김(self):
        # 사기 감지가 답한 말이 빠지면 문지기(#94)가 몇 마디 전의 때를 바로 앞 말로 본다
        extractor = FakeExtractor()
        c = conversation(extractor)
        c.handle("손주가 다음 주에 시험이래요")
        c.overhear("아들이 급하게 돈 보내 달래")
        c.handle("요즘 노래교실 다니는 게 제일 재밌어요")
        self.assertEqual(extractor.recents[-1][-1], "아들이 급하게 돈 보내 달래")

    def test_확인_후_등록(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST]), api)
        self.assertEqual(c.handle("내일 오후 세 시 반에 치과 예약 있어요", "m_1"),
                         "내일 오후 3시 반 치과 예약, 등록해 드릴까요?")
        self.assertEqual(api.bodies, [])  # 동의 전에는 호출하지 않음
        self.assertEqual(c.handle("네"), "내일 오후 3시 반 치과 예약, 등록해 두었어요.")
        self.assertEqual(api.bodies, [{
            "request_id": "rid-1", "user_id": "u_123", "kind": "appointment", "title": "치과 예약",
            "date": "2026-11-25", "time": "15:30", "time_hint": None, "repeat": None,
            "original_text": "내일 오후 세 시 반에 치과 예약 있어요",
            "source": {"conversation_id": "c_456", "message_id": "m_1"},
        }])

    def test_거절하면_등록하지_않음(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST]), api)
        c.handle("…")
        self.assertEqual(c.handle("아니 됐어요"), "알겠어요, 등록하지 않을게요.")
        self.assertEqual(api.bodies, [])

    def test_할_일이_없으면_None(self):
        c = conversation(FakeExtractor([]))
        self.assertIsNone(c.handle("날씨가 좋네요"))

    def test_추출_오류면_None(self):
        c = conversation(FakeExtractor(ExtractionError("APIConnectionError")))
        self.assertIsNone(c.handle("내일 치과"))

    def test_시각을_모르면_한_번_묻기(self):
        api = FakeApi()
        c = conversation(FakeExtractor([BANK]), api)
        self.assertEqual(c.handle("모레 은행 가야 해"), "은행 가기는 몇 시로 알려 드릴까요?")
        self.assertEqual(c.handle("오전 열 시"), "모레 오전 10시 은행 가기, 등록해 드릴까요?")
        c.handle("응")
        self.assertEqual((api.bodies[0]["time"], api.bodies[0]["time_hint"]), ("10:00", None))

    def test_B가_알림을_못_보내면_알려_드린다고_하지_않음(self):
        api = FakeApi(RegisterResult(CREATED, todo={"todo_id": "t_2", "title": "혈압약",
                                                    "next_at": "2026-11-25T08:00:00+09:00", "reminder": False}))
        c = conversation(FakeExtractor([PILL]), api)
        c.handle("…")
        self.assertEqual(c.handle("네"),
                         "매일 아침 혈압약, 등록해 두었어요. 알림은 아직 준비 중이라 소리로 알려 드리지 못해요.")

    def test_시각을_몰라도_시각_없이_등록(self):
        api = FakeApi(RegisterResult(CREATED, todo={"todo_id": "t_1", "title": "은행 가기",
                                                    "next_at": None, "reminder": False}))
        c = conversation(FakeExtractor([BANK]), api)
        c.handle("…")
        self.assertEqual(c.handle("아직 몰라요"), "모레 은행 가기, 등록해 드릴까요?")
        self.assertEqual(c.handle("네"), "모레 은행 가기, 등록해 두었어요. 시간을 몰라서 알림은 따로 드리지 않을게요.")
        self.assertEqual((api.bodies[0]["time"], api.bodies[0]["time_hint"]), (None, None))

    def test_대략적인_때로_대답(self):
        api = FakeApi()
        c = conversation(FakeExtractor([BANK]), api)
        c.handle("…")
        self.assertEqual(c.handle("점심 먹고"), "모레 점심 은행 가기, 등록해 드릴까요?")
        c.handle("네")
        self.assertEqual(api.bodies[0]["time_hint"], "noon")

    def test_여러_개면_하나씩(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST, PILL]), api)
        self.assertEqual(c.handle("…"), "내일 오후 3시 반 치과 예약, 등록해 드릴까요?")
        self.assertEqual(c.handle("네"),
                         "내일 오후 3시 반 치과 예약, 등록해 두었어요. 매일 아침 혈압약, 등록해 드릴까요?")
        self.assertEqual(c.handle("아니요"), "알겠어요, 등록하지 않을게요.")
        self.assertEqual([b["title"] for b in api.bodies], ["치과 예약"])

    def test_알아듣지_못하면_한_번_더_묻고_그래도_모르면_접음(self):
        api = FakeApi()
        ex = FakeExtractor([DENTIST], [])
        c = conversation(ex, api)
        c.handle("…")
        self.assertEqual(c.handle("음..."), "내일 오후 3시 반 치과 예약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.")
        # 두 번째도 못 알아들으면 접고, 등록된 줄 아시지 않게 알려 드림
        self.assertEqual(c.handle("손주가 왔어요"), "치과 예약은 등록하지 않았어요. 필요하시면 다시 말씀해 주세요.")
        self.assertEqual(ex.calls[-1], "손주가 왔어요")
        self.assertEqual(api.bodies, [])

    def test_같은_대화에서_같은_할_일은_다시_제안하지_않음(self):
        c = conversation(FakeExtractor([DENTIST], [DENTIST]))
        c.handle("…")
        c.handle("아니요")
        self.assertIsNone(c.handle("치과 가기 싫다"))

    def test_B_결과별_멘트(self):
        cases = [
            (RegisterResult(DUPLICATE, error_code="DUPLICATE_TODO", existing_todo_id="t_1"),
             "치과 예약은 이미 등록돼 있어요."),
            (RegisterResult(REJECTED, error_code="INVALID_DATE"),
             "이미 지난 날짜나 시각이라 등록하지 못했어요. 언제인지 다시 말씀해 주세요."),
            (RegisterResult(REJECTED, error_code="INVALID_REQUEST"), "제가 잘 못 알아들었어요. 다시 말씀해 주세요."),
            (RegisterResult(UNAVAILABLE), "지금은 등록이 잘 안 되네요. 조금 있다가 다시 말씀해 주세요."),
        ]
        for result, expected in cases:
            c = conversation(FakeExtractor([DENTIST]), FakeApi(result))
            c.handle("…")
            self.assertEqual(c.handle("네"), expected)

    def test_반복_복약은_date_없이_time_hint로(self):
        api = FakeApi(RegisterResult(CREATED, todo={"todo_id": "t_2", "title": "혈압약",
                                                    "next_at": "2026-11-25T08:00:00+09:00", "reminder": True}))
        c = conversation(FakeExtractor([PILL]), api)
        self.assertEqual(c.handle("…"), "매일 아침 혈압약, 등록해 드릴까요?")
        self.assertEqual(c.handle("네 해 주세요"), "매일 아침 혈압약, 등록해 두었어요. 오전 8시에 알려 드릴게요.")
        body = api.bodies[0]
        self.assertEqual((body["date"], body["time"], body["time_hint"], body["repeat"]),
                         (None, None, "morning", {"freq": "daily"}))


class ReviewFixTest(unittest.TestCase):
    """코드 리뷰에서 찾은 문제 (#22)."""

    def test_등록에_실패하면_다시_말할_때_다시_제안(self):
        api = FakeApi(RegisterResult(UNAVAILABLE))
        c = conversation(FakeExtractor([DENTIST], [DENTIST]), api)
        c.handle("…")
        self.assertEqual(c.handle("네"), "지금은 등록이 잘 안 되네요. 조금 있다가 다시 말씀해 주세요.")
        self.assertEqual(c.handle("내일 세 시 반 치과 예약 있어요"), "내일 오후 3시 반 치과 예약, 등록해 드릴까요?")
        self.assertEqual(c.handle("네"), "내일 오후 3시 반 치과 예약, 등록해 두었어요.")
        self.assertEqual(len(api.bodies), 2)
        self.assertNotEqual(api.bodies[0]["request_id"], api.bodies[1]["request_id"])  # 새 등록 시도

    def test_날짜가_지나서_실패하면_고친_날짜로_다시_제안(self):
        fixed = replace(DENTIST, date=dt.date(2026, 11, 26))
        c = conversation(FakeExtractor([DENTIST], [fixed]),
                         FakeApi(RegisterResult(REJECTED, error_code="INVALID_DATE")))
        c.handle("…")
        c.handle("네")
        self.assertEqual(c.handle("모레요"), "모레 오후 3시 반 치과 예약, 등록해 드릴까요?")

    def test_제목이_같아도_날짜가_다르면_다른_할_일(self):
        api = FakeApi()
        next_week = replace(DENTIST, date=dt.date(2026, 12, 1))
        c = conversation(FakeExtractor([DENTIST], [next_week]), api)
        c.handle("…")
        c.handle("네")
        self.assertEqual(c.handle("다음 주 화요일에도 치과 예약 있어"),
                         "12월 1일 화요일 오후 3시 반 치과 예약, 등록해 드릴까요?")

    def test_등록한_할_일은_다시_말해도_제안하지_않음(self):
        c = conversation(FakeExtractor([BANK], [BANK]))
        c.handle("모레 은행 가야 해")
        c.handle("오전 열 시")
        c.handle("네")
        self.assertIsNone(c.handle("모레 은행 가는 거 잊으면 안 돼"))  # 시각을 채우기 전 모양으로 다시 나와도

    def test_확인_중에_말한_새_할_일은_뒤에_묻기(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST], [BANK]), api)
        c.handle("…")
        self.assertEqual(c.handle("아 그리고 모레 은행 가야 해"), "내일 오후 3시 반 치과 예약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.")
        self.assertEqual(c.handle("네"),
                         "내일 오후 3시 반 치과 예약, 등록해 두었어요. 은행 가기는 몇 시로 알려 드릴까요?")

    def test_두_번_못_알아들어도_새_할_일은_남김(self):
        c = conversation(FakeExtractor([DENTIST], [], [BANK]))
        c.handle("…")
        c.handle("음...")
        self.assertEqual(c.handle("모레 은행 가야 해"),
                         "치과 예약은 등록하지 않았어요. 필요하시면 다시 말씀해 주세요. 은행 가기는 몇 시로 알려 드릴까요?")

    def test_거절한_뒤_그래도는_동의로_보지_않음(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST]), api)
        c.handle("…")
        self.assertEqual(c.handle("그래도 안 할래요"), "알겠어요, 등록하지 않을게요.")
        self.assertEqual(api.bodies, [])


MEDS = TodoDraft("task", "약 타러 가기", "내일 6시에 약 타러 가야 해",
                 date=dt.date(2026, 11, 25), time=dt.time(18, 0), message_id="m_1")


class SecondReviewTest(unittest.TestCase):
    """두 번째 코드 리뷰 (#72): 되묻기, 확인 질문에서 시각 바로잡기."""

    def test_되물으면_등록하지_않고_내용을_다시_읽음(self):
        for text in ("네?", "네? 뭐라고요?", "예? 다시 말해 줘", "어? 뭐라고?", "응?", "뭐라고요", "잘 못 들었어요"):
            api = FakeApi()
            c = conversation(FakeExtractor([DENTIST]), api)
            c.handle("…")
            self.assertEqual(c.handle(text),
                             "내일 오후 3시 반 치과 예약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.", text)
            self.assertEqual(api.bodies, [], text)
            self.assertEqual(c.handle("네"), "내일 오후 3시 반 치과 예약, 등록해 두었어요.", text)

    def test_확인_질문에서_시각을_바로잡음(self):
        api = FakeApi()
        c = conversation(FakeExtractor([MEDS]), api)
        self.assertEqual(c.handle("내일 6시에 약 타러 가야 해"), "내일 오후 6시 약 타러 가기, 등록해 드릴까요?")
        self.assertEqual(c.handle("아니 아침 여섯 시"), "내일 오전 6시 약 타러 가기, 등록해 드릴까요?")
        self.assertEqual(api.bodies, [])
        self.assertEqual(c.handle("네"), "내일 오전 6시 약 타러 가기, 등록해 두었어요.")
        self.assertEqual(api.bodies[0]["time"], "06:00")

    def test_네_없이_시각만_말해도_바로잡음(self):
        c = conversation(FakeExtractor([MEDS]))
        c.handle("…")
        self.assertEqual(c.handle("새벽 다섯 시 반"), "내일 새벽 5시 반 약 타러 가기, 등록해 드릴까요?")

    def test_바로잡을_때_추출기가_같은_할_일을_다시_뽑아도_하나만(self):
        fixed = replace(MEDS, time=dt.time(6, 0))
        api = FakeApi()
        c = conversation(FakeExtractor([MEDS], [fixed]), api)
        c.handle("…")
        self.assertEqual(c.handle("아니 아침 여섯 시"), "내일 오전 6시 약 타러 가기, 등록해 드릴까요?")
        self.assertEqual(c.handle("네"), "내일 오전 6시 약 타러 가기, 등록해 두었어요.")  # 다시 묻지 않음
        self.assertEqual(len(api.bodies), 1)

    def test_바로잡은_뒤_거절하면_처음_말을_다시_해도_제안하지_않음(self):
        c = conversation(FakeExtractor([MEDS], [], [MEDS]))
        c.handle("…")
        c.handle("아니 아침 여섯 시")
        self.assertEqual(c.handle("아니요"), "알겠어요, 등록하지 않을게요.")
        self.assertIsNone(c.handle("내일 6시에 약 타러 가야 해"))

    def test_같은_시각이면_바로잡기가_아님(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST]), api)
        c.handle("…")
        self.assertEqual(c.handle("네, 세 시 반 맞아요"), "내일 오후 3시 반 치과 예약, 등록해 두었어요.")

    def test_동의하면서_제목의_때_낱말은_바로잡기로_보지_않음(self):
        evening = TodoDraft("medication", "저녁 혈압약", "…", time=dt.time(19, 0), repeat=Repeat("daily"))
        c = conversation(FakeExtractor([evening]))
        c.handle("…")
        self.assertEqual(c.handle("네 저녁 혈압약 맞아"), "매일 오후 7시 저녁 혈압약, 등록해 두었어요.")

    def test_확인_중_다른_할_일의_시각은_바로잡기가_아님(self):
        hospital = TodoDraft("appointment", "병원", "…", date=dt.date(2026, 11, 26), time=dt.time(15, 0))
        c = conversation(FakeExtractor([DENTIST], [hospital]))
        c.handle("…")
        self.assertEqual(c.handle("그리고 모레 3시에 병원"),
                         "내일 오후 3시 반 치과 예약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.")
        self.assertEqual(c.handle("네"),
                         "내일 오후 3시 반 치과 예약, 등록해 두었어요. 모레 오후 3시 병원, 등록해 드릴까요?")



class ThirdReviewTest(unittest.TestCase):
    """세 번째 코드 리뷰 (#72): 동의하며 같은 시각을 다시 말함, 물음표 붙은 동의, 제목이 조금 다른 같은 할 일."""

    def test_동의하면서_오전오후_없이_같은_시각을_말하면_그대로_등록(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        midnight = TodoDraft("medication", "수면제", "…", date=dt.date(2026, 11, 25), time=dt.time(0, 0))
        cases = (
            (evening, "네, 일곱 시요", "19:00"),
            (evening, "네 7시 맞아요", "19:00"),
            (evening, "일곱 시", "19:00"),  # 대답이 애매해도 같게
            (midnight, "네 열두 시", "00:00"),
            (DENTIST, "네 세 시 반이요", "15:30"),
        )
        for draft, text, expected in cases:
            api = FakeApi()
            c = conversation(FakeExtractor([draft]), api)
            c.handle("…")
            reply = c.handle(text)
            if api.bodies == []:  # 애매한 대답이면 한 번 더 묻고, 시각은 그대로
                self.assertIn("네, 아니요로 말씀해 주세요", reply, text)
                c.handle("네")
            self.assertEqual(api.bodies[0]["time"], expected, text)

    def test_오전오후를_말하면_같은_숫자라도_바로잡음(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        c = conversation(FakeExtractor([evening]))
        c.handle("…")
        self.assertEqual(c.handle("아니 아침 일곱 시"), "내일 오전 7시 혈압약, 등록해 드릴까요?")

    def test_물음표가_붙은_부탁도_동의(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST]), api)
        c.handle("…")
        self.assertEqual(c.handle("등록해 줄래?"), "내일 오후 3시 반 치과 예약, 등록해 두었어요.")
        self.assertEqual(len(api.bodies), 1)

    def test_되물은_뒤_물음표_붙은_동의(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST]), api)
        c.handle("…")
        c.handle("네?")
        self.assertEqual(c.handle("네 등록해 줄래요?"), "내일 오후 3시 반 치과 예약, 등록해 두었어요.")

    def test_바로잡을_때_제목이_조금_달라도_같은_할_일(self):
        fixed = replace(MEDS, title=MEDS.title + " 꼭", time=dt.time(6, 0))
        other_title = replace(MEDS, title="약국", time=dt.time(6, 0))  # 제목이 달라도 종류·날짜가 같으면 같은 할 일
        for again in (fixed, other_title):
            api = FakeApi()
            c = conversation(FakeExtractor([MEDS], [again]), api)
            c.handle("…")
            self.assertEqual(c.handle("아니 아침 여섯 시"), "내일 오전 6시 약 타러 가기, 등록해 드릴까요?")
            self.assertEqual(c.handle("네"), "내일 오전 6시 약 타러 가기, 등록해 두었어요.")
            self.assertEqual(len(api.bodies), 1)



EYE = TodoDraft("appointment", "안과", "…", date=dt.date(2026, 11, 25), time=dt.time(11, 0))
BANK_TALK = TodoDraft("appointment", "은행 상담", "…", date=dt.date(2026, 11, 25))
DENTIST_3 = replace(DENTIST, time=dt.time(15, 0))


class FourthReviewTest(unittest.TestCase):
    """네 번째 코드 리뷰 (#72): 바로잡는 말의 다른 할 일이 사라짐, 물음표 붙은 "그래?"·"맞아?"."""

    def test_시각을_바로잡는_말에_함께_말한_다른_할_일도_물음(self):
        for other, question in ((EYE, "내일 오전 11시 안과, 등록해 드릴까요?"),
                                (BANK_TALK, "은행 상담은 몇 시로 알려 드릴까요?")):
            api = FakeApi()
            c = conversation(FakeExtractor([DENTIST_3], [replace(DENTIST_3, time=dt.time(16, 0)), other]), api)
            c.handle("…")
            self.assertEqual(c.handle("아니 네 시야, 그리고 또 있어"), "내일 오후 4시 치과 예약, 등록해 드릴까요?")
            reply = c.handle("네")
            self.assertTrue(reply.startswith("내일 오후 4시 치과 예약, 등록해 두었어요."), reply)
            self.assertIn(question, reply)  # 소리 없이 사라지지 않음
            self.assertEqual(api.bodies[0]["time"], "16:00")

    def test_다른_할_일만_있어도_시각은_바로잡음(self):
        # 예전에는 같은 말에 다른 할 일이 있으면 바로잡지 않고 "아니"를 거절로 처리해 치과를 접었음
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST_3], [EYE]), api)
        c.handle("…")
        self.assertEqual(c.handle("아니 네 시야, 열한 시에 안과도"), "내일 오후 4시 치과 예약, 등록해 드릴까요?")
        self.assertIn("내일 오전 11시 안과", c.handle("네"))

    def test_동의하며_말한_다른_할_일의_시각은_바로잡기가_아님(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST_3], [EYE]), api)
        c.handle("…")
        reply = c.handle("네, 그리고 내일 오전 열한 시 안과도 가야 돼")
        self.assertEqual(reply, "내일 오후 3시 치과 예약, 등록해 두었어요. 내일 오전 11시 안과, 등록해 드릴까요?")
        self.assertEqual(api.bodies[0]["time"], "15:00")

    def test_물음표가_붙은_그래_맞아는_동의가_아님(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        for text in ("그래?", "그래요?", "맞아?", "맞아요?", "오후 일곱 시 맞아?", "좋아?", "정말 그렇게 해?", "뭐 해 줘?"):
            api = FakeApi()
            c = conversation(FakeExtractor([evening]), api)
            c.handle("…")
            self.assertEqual(c.handle(text), "내일 오후 7시 혈압약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.", text)
            self.assertEqual(api.bodies, [], text)

    def test_오전오후_없이_가까운_시각으로_고치면_오전오후_유지(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        cases = ((evening, "아니 일곱 시 반", "내일 오후 7시 반 혈압약"),
                 (evening, "아니 여섯 시 반", "내일 오후 6시 반 혈압약"),
                 (DENTIST_3, "아니 아홉 시", "내일 오전 9시 치과 예약"),  # 멀면 지금 규칙대로
                 (evening, "아니 아침 일곱 시 반", "내일 오전 7시 반 혈압약"))  # 말했으면 그대로
        for draft, text, expected in cases:
            c = conversation(FakeExtractor([draft]))
            c.handle("…")
            self.assertEqual(c.handle(text), expected + ", 등록해 드릴까요?", text)



class FifthReviewTest(unittest.TestCase):
    """자체 코드 리뷰 (#72): 오전·오후 유지와 다른 할 일 시각, "아니, 일곱 시", 시각 든 거절, 시각 질문의 새 할 일."""

    def test_오전오후를_바꾼_시각과_다른_할_일의_시각을_시곗바늘로_비교(self):
        late = TodoDraft("medication", "수면제", "…", date=dt.date(2026, 11, 25), time=dt.time(22, 30))
        api = FakeApi()
        c = conversation(FakeExtractor([late], [EYE]), api)
        c.handle("…")
        reply = c.handle("네, 그리고 열한 시에 안과도")
        self.assertEqual(reply, "내일 오후 10시 반 수면제, 등록해 두었어요. 내일 오전 11시 안과, 등록해 드릴까요?")
        self.assertEqual(api.bodies[0]["time"], "22:30")

    def test_아니_같은_숫자면_반대쪽으로_바로잡음(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        c = conversation(FakeExtractor([evening]))
        c.handle("…")
        self.assertEqual(c.handle("아니, 일곱 시"), "내일 오전 7시 혈압약, 등록해 드릴까요?")

    def test_아니_같은_숫자인데_반대쪽이_드문_시각이면_그대로_다시_여쭘(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST_3]), api)
        c.handle("…")
        # 새벽 3시로 바꾸지 않고, 바꿀 모양을 몰라 못 알아들은 것으로 쳐서 다시 여쭘
        self.assertEqual(c.handle("아니, 세 시"), "내일 오후 3시 치과 예약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.")
        self.assertEqual(c.handle("네"), "내일 오후 3시 치과 예약, 등록해 두었어요.")

    def test_시각이_든_분명한_거절은_거절(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST_3]), api)
        c.handle("…")
        self.assertEqual(c.handle("아니요, 네 시엔 다른 일 있어서 안 가요"), "알겠어요, 등록하지 않을게요.")
        self.assertEqual(api.bodies, [])

    def test_말고로_바로잡는_말은_거절이_아님(self):
        c = conversation(FakeExtractor([DENTIST_3]))
        c.handle("…")
        self.assertEqual(c.handle("아니 오후 세 시 말고 오후 네 시"), "내일 오후 4시 치과 예약, 등록해 드릴까요?")

    def test_시각을_묻는_질문에_함께_말한_할_일도_물음(self):
        dentist = replace(DENTIST, time=None)
        again = replace(DENTIST, time=dt.time(15, 0))  # 추출기가 지금 할 일을 시각과 함께 다시 뽑아도 하나만
        api = FakeApi()
        c = conversation(FakeExtractor([dentist], [again, BANK]), api)
        self.assertEqual(c.handle("…"), "치과 예약은 몇 시로 알려 드릴까요?")
        self.assertEqual(c.handle("세 시요, 그리고 모레 은행도 가야 해"), "내일 오후 3시 치과 예약, 등록해 드릴까요?")
        self.assertEqual(c.handle("네"), "내일 오후 3시 치과 예약, 등록해 두었어요. 은행 가기는 몇 시로 알려 드릴까요?")
        self.assertEqual(len(api.bodies), 1)


class SixthReviewTest(unittest.TestCase):
    """다섯 번째 코드 리뷰 (#72): "네 시죠"를 동의로 읽음, 네/아니요와 함께 말한 할 일이 사라짐."""

    def test_네_시로_시작하는_바로잡기는_동의가_아님(self):
        for text in ("네 시죠", "네 시였어", "네 시만 돼", "네 시고", "네 시래", "네 시던가", "네 시를 말한 거야",
                     "아니 네 시였어"):
            api = FakeApi()
            c = conversation(FakeExtractor([DENTIST_3]), api)
            c.handle("…")
            self.assertEqual(c.handle(text), "내일 오후 4시 치과 예약, 등록해 드릴까요?", text)
            self.assertEqual(api.bodies, [], text)
        c = conversation(FakeExtractor([DENTIST_3]))
        c.handle("…")
        self.assertEqual(c.handle("아니 다섯 시만 돼"), "내일 오후 5시 치과 예약, 등록해 드릴까요?")

    def test_네_시로_시작하는데_시각이_아니면_다시_여쭘(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST_3]), api)
        c.handle("…")
        self.assertEqual(c.handle("네 시간 없어"), "내일 오후 3시 치과 예약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.")
        self.assertEqual(api.bodies, [])

    def test_네_아니요와_함께_말한_할_일도_물음(self):
        cases = (("네, 그리고 모레 은행도 가야 해", BANK, "내일 오후 3시 치과 예약, 등록해 두었어요.",
                  "은행 가기는 몇 시로 알려 드릴까요?"),
                 ("네, 그리고 매일 아침 혈압약도 먹어야 해", PILL, "내일 오후 3시 치과 예약, 등록해 두었어요.",
                  "혈압약"),
                 ("아니 안 갈래, 대신 모레 은행은 가야 해", BANK, "알겠어요, 등록하지 않을게요.",
                  "은행 가기는 몇 시로 알려 드릴까요?"))
        for text, other, first, question in cases:
            c = conversation(FakeExtractor([DENTIST_3], [DENTIST_3, other]))
            c.handle("…")
            reply = c.handle(text)
            self.assertTrue(reply.startswith(first), reply)
            self.assertIn(question, reply)
            self.assertNotIn("치과 예약, 등록해 드릴까요", reply)  # 다시 뽑은 지금 할 일은 또 묻지 않음

    def test_네_한_마디면_추출기를_부르지_않음(self):
        ex = FakeExtractor([DENTIST_3])
        c = conversation(ex)
        c.handle("…")
        c.handle("네")
        self.assertEqual(ex.calls, ["…"])


class SeventhReviewTest(unittest.TestCase):
    """#72 승인 리뷰와 그 앞 리뷰의 사소한 것."""

    def test_쉼표_없는_시키다는_동의(self):
        for text in ("네 시키는 대로 해", "네 시켰어요", "네 시킬게요"):
            api = FakeApi()
            c = conversation(FakeExtractor([DENTIST_3]), api)
            c.handle("…")
            self.assertEqual(c.handle(text), "내일 오후 3시 치과 예약, 등록해 두었어요.", text)
            self.assertEqual(api.bodies[0]["time"], "15:00", text)

    def test_시누이는_시각이_아님(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST_3]), api)
        c.handle("…")
        self.assertEqual(c.handle("네 시누이도 같이 가요"), "내일 오후 3시 치과 예약, 등록해 두었어요.")
        self.assertEqual(api.bodies[0]["time"], "15:00")

    def test_시각과_함께_한_괜찮아_됐어는_바로잡기(self):
        for text in ("아니 네 시가 괜찮아", "네 시로 해도 괜찮아", "네 시면 됐어"):
            api = FakeApi()
            c = conversation(FakeExtractor([DENTIST_3]), api)
            c.handle("…")
            self.assertEqual(c.handle(text), "내일 오후 4시 치과 예약, 등록해 드릴까요?", text)
            self.assertEqual(api.bodies, [], text)
        c = conversation(FakeExtractor([DENTIST_3]))
        c.handle("…")
        self.assertEqual(c.handle("괜찮아요"), "알겠어요, 등록하지 않을게요.")  # 시각이 없으면 그대로 사양

    def test_시각_없는_말고는_몇_시인지_다시_물음(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        api = FakeApi()
        c = conversation(FakeExtractor([evening]), api)
        c.handle("…")
        self.assertEqual(c.handle("아니 일곱 시 말고"), "혈압약은 몇 시로 알려 드릴까요?")
        self.assertEqual(c.handle("여덟 시"), "내일 오전 8시 혈압약, 등록해 드릴까요?")
        self.assertEqual(c.handle("네"), "내일 오전 8시 혈압약, 등록해 두었어요.")
        self.assertEqual(api.bodies[0]["time"], "08:00")

    def test_같은_바로잡기를_되풀이하면_거절로_접음(self):
        api = FakeApi()
        c = conversation(FakeExtractor([DENTIST_3], [DENTIST_3], [DENTIST_3]), api)
        c.handle("…")
        c.handle("아니, 세 시")
        self.assertEqual(c.handle("아니, 세 시"), "알겠어요, 등록하지 않을게요.")
        self.assertEqual(api.bodies, [])
        self.assertIsNone(c.handle("치과 예약 있어"))  # 거절한 것은 다시 제안하지 않음

    def test_잊지_말고는_시각을_빼는_말이_아님(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        api = FakeApi()
        c = conversation(FakeExtractor([evening], []), api)
        c.handle("…")
        self.assertEqual(c.handle("네, 일곱 시에 잊지 말고 알려 줘"), "내일 오후 7시 혈압약, 등록해 두었어요.")
        self.assertEqual(api.bodies[0]["time"], "19:00")

    def test_시각보다_앞의_됐어는_거절(self):
        for text in ("아니 됐어, 일곱 시엔 바빠", "아니요 괜찮습니다 일곱 시에 다른 일 있어요"):
            evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
            api = FakeApi()
            c = conversation(FakeExtractor([evening], []), api)
            c.handle("…")
            self.assertEqual(c.handle(text), "알겠어요, 등록하지 않을게요.", text)
            self.assertEqual(api.bodies, [], text)

    def test_같은_시각이_괜찮다면_뒤집지_않음(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        api = FakeApi()
        c = conversation(FakeExtractor([evening], []), api)
        c.handle("…")
        self.assertEqual(c.handle("일곱 시가 괜찮아"), "내일 오후 7시 혈압약, 등록해 드릴까요? 네, 아니요로 말씀해 주세요.")
        self.assertEqual(api.bodies, [])

    def test_말고가_둘이어도_바꾼_시각을_씀(self):
        c = conversation(FakeExtractor([DENTIST_3], []))
        c.handle("…")
        self.assertEqual(c.handle("세 시 말고 네 시로 해 줘, 치과 말고 병원"), "내일 오후 4시 치과 예약, 등록해 드릴까요?")

    def test_다른_할_일의_시각_말고는_지금_시각을_빼지_않음(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        api = FakeApi()
        c = conversation(FakeExtractor([evening], [BANK]), api)
        c.handle("…")
        reply = c.handle("네, 그리고 열 시 말고 내일 은행")
        self.assertTrue(reply.startswith("내일 오후 7시 혈압약, 등록해 두었어요."), reply)
        self.assertEqual(api.bodies[0]["time"], "19:00")

    def test_이어_붙인_말_없이_길게_말한_할_일도_물음(self):
        c = conversation(FakeExtractor([DENTIST_3], [BANK]))
        c.handle("…")
        reply = c.handle("네 우체국 가서 소포 부치기 추가해 줘")
        self.assertIn("은행 가기는 몇 시로 알려 드릴까요?", reply)  # FakeExtractor가 돌려준 할 일

    def test_지금_할_일을_되풀이한_동의는_추출기를_부르지_않음(self):
        evening = TodoDraft("medication", "저녁 혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        for text in ("네, 저녁 혈압약 맞아요", "네 그래도 돼요"):
            ex = FakeExtractor([evening])
            c = conversation(ex)
            c.handle("…")
            c.handle(text)
            self.assertEqual(ex.calls, ["…"], text)

    def test_공손한_동의는_추출기를_부르지_않음(self):
        for text in ("네 그렇게 해 주세요", "응 그래 그렇게 해 줘 고마워"):
            ex = FakeExtractor([DENTIST_3])
            c = conversation(ex)
            c.handle("…")
            self.assertEqual(c.handle(text), "내일 오후 3시 치과 예약, 등록해 두었어요.", text)
            self.assertEqual(ex.calls, ["…"], text)

    def test_이어_붙인_말_없이_말한_할_일도_물음(self):
        c = conversation(FakeExtractor([DENTIST_3], [BANK]))
        c.handle("…")
        reply = c.handle("네 은행도 가야 해")
        self.assertIn("은행 가기는 몇 시로 알려 드릴까요?", reply)


    def test_시각_말고_대략의_때로_바꿈(self):
        four = replace(DENTIST_3, time=dt.time(16, 0))
        api = FakeApi()
        c = conversation(FakeExtractor([four], []), api)
        c.handle("…")
        self.assertEqual(c.handle("네 시 말고 저녁에"), "내일 저녁 치과 예약, 등록해 드릴까요?")
        self.assertEqual(api.bodies, [])

    def test_예약_응급실_같은_낱말은_새_할_일로_봄(self):
        from companion.todos.parse import says_more
        self.assertTrue(says_more("네 치과 예약도 해 줘", "오늘 오후 3시 혈압약"))
        self.assertTrue(says_more("네, 내일 병원 가요", "내일 오후 3시 치과"))
        self.assertTrue(says_more("응 응급실 들러야지"))
        self.assertFalse(says_more("네 그래도 돼요"))
        self.assertFalse(says_more("네네 고마워요"))

    def test_말고가_시각_앞에도_있으면_시각을_뺌(self):
        evening = TodoDraft("medication", "혈압약", "…", date=dt.date(2026, 11, 25), time=dt.time(19, 0))
        c = conversation(FakeExtractor([evening], []))
        c.handle("…")
        self.assertEqual(c.handle("그거 말고 일곱 시 말고"), "혈압약은 몇 시로 알려 드릴까요?")




def carded(extractor, api=None):
    """card_id를 차례로 tc_1, tc_2 … 로 만드는 흐름."""
    c = conversation(extractor, api)
    ids = iter(f"tc_{i}" for i in range(1, 100))
    c.new_card_id = lambda: next(ids)
    return c


class CardTest(unittest.TestCase):
    """앱 T5 확인 카드: 소리로 묻는 것과 같은 내용 + 버튼은 말로 대답한 것과 같이."""

    def test_확인_카드와_버튼으로_등록(self):
        api = FakeApi()
        c = carded(FakeExtractor([DENTIST]), api)
        self.assertIsNone(c.card())
        c.handle("내일 오후 세 시 반에 치과 예약 있어요", "m_1")
        self.assertEqual(c.card(), {
            "card_id": "tc_1", "stage": "confirm", "title": "치과 예약", "date": "2026-11-25", "date_phrase": "내일",
            "time_phrase": "오후 3시 반", "repeat_phrase": None, "more": False,
        })
        self.assertIsNone(c.closed)
        self.assertEqual(c.answer("tc_1", "yes", "m_2"), "내일 오후 3시 반 치과 예약, 등록해 두었어요.")
        self.assertEqual(len(api.bodies), 1)
        self.assertEqual(c.closed, {"card_id": "tc_1", "result": "registered", "todo_id": "t_001",
                                    "next_at": "2026-11-25T15:30:00+09:00", "reminder": True})
        self.assertIsNone(c.card())
        c.handle("날씨 좋네")
        self.assertIsNone(c.closed)  # 다음 마디에서 지움

    def test_지난_카드나_그_단계에_없는_버튼은_아무것도_하지_않음(self):
        api = FakeApi()
        c = carded(FakeExtractor([DENTIST]), api)
        c.handle("…")
        self.assertIsNone(c.answer("tc_9", "yes"))
        self.assertIsNone(c.answer("tc_1", "morning"))  # 확인 카드에 시각 버튼
        self.assertEqual(api.bodies, [])
        self.assertEqual(c.card()["card_id"], "tc_1")
        c.handle("아니요")  # 말로 대답하면 카드가 끝남
        self.assertIsNone(c.answer("tc_1", "yes"))
        self.assertEqual(api.bodies, [])

    def test_시각을_묻는_카드_버튼(self):
        c = carded(FakeExtractor([BANK]))
        self.assertEqual(c.handle("모레 은행 가야 해"), "은행 가기는 몇 시로 알려 드릴까요?")
        card = c.card()
        self.assertEqual((card["card_id"], card["stage"], card["time_phrase"], card["date_phrase"]),
                         ("tc_1", "ask_time", None, "모레"))
        self.assertEqual(c.answer("tc_1", "morning"), "모레 아침 은행 가기, 등록해 드릴까요?")
        card = c.card()
        self.assertEqual((card["card_id"], card["stage"], card["time_phrase"]), ("tc_2", "confirm", "아침"))
        self.assertIsNone(c.closed)  # 같은 할 일이 다음 단계로 (끝난 것이 아님)

    def test_시각을_모르면_몰라요_버튼(self):
        c = carded(FakeExtractor([BANK]))
        c.handle("…")
        self.assertEqual(c.answer("tc_1", "unknown"), "모레 은행 가기, 등록해 드릴까요?")
        self.assertEqual((c.card()["stage"], c.card()["time_phrase"]), ("confirm", None))

    def test_여럿이면_하나씩_하나_더_있어요(self):
        c = carded(FakeExtractor([DENTIST, PILL]))
        c.handle("…")
        self.assertEqual((c.card()["card_id"], c.card()["more"]), ("tc_1", True))
        c.answer("tc_1", "no")
        self.assertEqual(c.closed, {"card_id": "tc_1", "result": "declined"})
        card = c.card()
        self.assertEqual((card["card_id"], card["title"], card["repeat_phrase"], card["date"], card["more"]),
                         ("tc_2", "혈압약", "매일", None, False))

    def test_시각을_바로잡으면_새_카드(self):
        c = carded(FakeExtractor([DENTIST]))
        c.handle("…")
        c.handle("아니, 아침 여섯 시")
        self.assertEqual((c.card()["card_id"], c.card()["time_phrase"]), ("tc_2", "오전 6시"))
        self.assertIsNone(c.closed)

    def test_결과_이미_있음_실패_두_번_못_알아들음(self):
        dup = RegisterResult(DUPLICATE, error_code="DUPLICATE_TODO", existing_todo_id="t_7")
        c = carded(FakeExtractor([DENTIST]), FakeApi(dup))
        c.handle("…")
        c.answer("tc_1", "yes")
        self.assertEqual(c.closed, {"card_id": "tc_1", "result": "already", "existing_todo_id": "t_7"})

        c = carded(FakeExtractor([DENTIST]), FakeApi(RegisterResult(UNAVAILABLE)))
        c.handle("…")
        c.answer("tc_1", "yes")
        self.assertEqual(c.closed, {"card_id": "tc_1", "result": "failed"})

        c = carded(FakeExtractor([DENTIST]))
        c.handle("…")
        c.handle("음")
        self.assertIsNone(c.closed)  # 한 번은 다시 여쭘 (같은 카드)
        self.assertEqual(c.card()["card_id"], "tc_1")
        c.handle("글쎄")
        self.assertEqual(c.closed, {"card_id": "tc_1", "result": "not_registered"})
        self.assertIsNone(c.card())


if __name__ == "__main__":
    unittest.main()
