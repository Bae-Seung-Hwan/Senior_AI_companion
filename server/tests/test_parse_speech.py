import datetime as dt
import unittest

from companion.todos import speech
from companion.todos.models import Repeat, TodoDraft
from companion.todos.parse import NO, UNKNOWN_TIME, YES, parse_time_answer, parse_yes_no

TODAY = dt.date(2026, 11, 24)  # 화요일


class YesNoTest(unittest.TestCase):
    def test_yes(self):
        for text in ("네", "네, 해 주세요", "응", "어 그래", "예.", "좋아요", "등록해 줘", "그렇게 해 주세요", "부탁해요"):
            self.assertEqual(parse_yes_no(text), YES, text)

    def test_no(self):
        for text in ("아니요", "아니 됐어", "괜찮아요", "하지 마", "필요 없어요", "나중에 할게", "싫어"):
            self.assertEqual(parse_yes_no(text), NO, text)

    def test_흔한_거절_표현(self):
        for text in ("하지 말아요", "안 할래요", "안 돼요", "그래도 안 할래요", "그건 됐고요", "싫다"):
            self.assertEqual(parse_yes_no(text), NO, text)

    def test_그래도는_동의가_아님(self):
        self.assertIsNone(parse_yes_no("그래도 좀..."))
        self.assertEqual(parse_yes_no("그래요"), YES)

    def test_겹쳐_말해도_동의(self):
        for text in ("네네", "예예", "응응", "네네 해 주세요", "넵"):
            self.assertEqual(parse_yes_no(text), YES, text)

    def test_되묻는_말은_동의가_아님(self):
        for text in ("네?", "네? 뭐라고요?", "어? 뭐라고?", "예? 다시 말해 줘", "응?", "뭐라고요", "잘 안 들려요",
                     "못 들었어요", "네 뭐라고요"):  # 마지막은 STT가 물음표를 빼먹은 경우
            self.assertIsNone(parse_yes_no(text), text)

    def test_물음표가_붙은_부탁은_동의(self):
        for text in ("등록해 줄래?", "네 그렇게 해 줄래요?", "응 알려 줄래?", "네 등록해 줄래요?", "해 줄래?"):
            self.assertEqual(parse_yes_no(text), YES, text)
        for text in ("네?", "예?", "네네?", "등록해 줄래? 뭐라고?"):  # 대답 낱말뿐이거나 되묻는 낱말이 있으면 되묻기
            self.assertIsNone(parse_yes_no(text), text)

    def test_물음표가_붙으면_부탁하는_말투만_동의(self):
        for text in ("그래?", "그래요?", "맞아?", "맞아요?", "오후 일곱 시 맞아?", "좋아?", "정말 그렇게 해?", "뭐 해 줘?",
                     "뭘 해 줘?"):
            self.assertIsNone(parse_yes_no(text), text)
        for text in ("그래", "맞아요", "좋아"):  # 물음표가 없으면 그대로 동의
            self.assertEqual(parse_yes_no(text), YES, text)

    def test_물음표와_묻는_낱말이_있으면_부탁하는_말투라도_되묻기(self):
        for text in ("그걸 왜 등록해?", "누가 해 줘?", "언제 알려 줘?", "어디 등록해?", "어떻게 해 줘?", "몇 시에 알려 줘?"):
            self.assertIsNone(parse_yes_no(text), text)

    def test_아니_뭐라고는_되묻기(self):
        for text in ("아니 뭐라고요?", "아니 잘 안 들려"):
            self.assertIsNone(parse_yes_no(text), text)
        self.assertEqual(parse_yes_no("아니요?"), NO)

    def test_잊지_말고는_거절이_아님(self):
        for text in ("네 잊지 말고 꼭 알려 줘", "까먹지 말고 알려 줘요", "응 잊지 마"):
            self.assertEqual(parse_yes_no(text), YES, text)
        self.assertEqual(parse_yes_no("하지 말고 그냥 둬"), NO)

    def test_unclear(self):
        for text in ("", "음...", "어제 병원 갔다 왔어", "손주가 왔어요"):
            self.assertIsNone(parse_yes_no(text), text)


class TimeAnswerTest(unittest.TestCase):
    def test_exact(self):
        cases = {
            "세 시 반": dt.time(15, 30),       # 오전·오후 없는 1~6시 → 오후
            "오후 3시": dt.time(15, 0),
            "오전 10시": dt.time(10, 0),
            "10시": dt.time(10, 0),
            "아침 8시": dt.time(8, 0),          # 정확한 시각이 대략적인 때보다 먼저
            "저녁 일곱 시": dt.time(19, 0),
            "열두 시": dt.time(12, 0),
            "밤 12시": dt.time(0, 0),
            "두 시 십오 분": dt.time(14, 15),
            "9시 45분에 해 줘": dt.time(9, 45),
            "오후 네 시 삼십 분": dt.time(16, 30),
        }
        for text, expected in cases.items():
            self.assertEqual(parse_time_answer(text), expected, text)

    def test_낮_점심은_오후(self):
        self.assertEqual(parse_time_answer("점심 1시에"), dt.time(13, 0))
        self.assertEqual(parse_time_answer("낮 3시"), dt.time(15, 0))
        self.assertEqual(parse_time_answer("낮 12시"), dt.time(12, 0))
        self.assertEqual(parse_time_answer("낮 11시"), dt.time(11, 0))

    def test_고유어_분(self):
        self.assertEqual(parse_time_answer("세 시 다섯 분"), dt.time(15, 5))
        self.assertEqual(parse_time_answer("열 시 열다섯 분"), dt.time(10, 15))
        self.assertEqual(parse_time_answer("두 시 스무 분"), None)  # "스무"는 아직 못 읽음 → 정각으로 바꾸지 않음
        self.assertIsNone(parse_time_answer("두 시 몇 분"))

    def test_시간은_시각이_아님(self):
        self.assertIsNone(parse_time_answer("두 시간 있다가요"))
        self.assertIsNone(parse_time_answer("한 시간 뒤에"))

    def test_시로_시작하는_낱말은_시각이_아님(self):
        for text in ("네, 시키는 대로 해 줘", "네 시작해", "네 시장 가요", "세 시계 봐"):
            self.assertIsNone(parse_time_answer(text), text)
        for text, expected in (("세 시에요", dt.time(15, 0)), ("세시쯤", dt.time(15, 0)), ("세시십오분", dt.time(15, 15)),
                               ("세 시 전에", dt.time(15, 0)), ("세 시.", dt.time(15, 0)), ("세시요", dt.time(15, 0))):
            self.assertEqual(parse_time_answer(text), expected, text)

    def test_밤_한두_시는_새벽(self):
        self.assertEqual(parse_time_answer("밤 두 시에 약 먹어"), dt.time(2, 0))
        self.assertEqual(parse_time_answer("밤 1시"), dt.time(1, 0))
        self.assertEqual(parse_time_answer("밤 열 시"), dt.time(22, 0))
        self.assertEqual(parse_time_answer("밤 12시"), dt.time(0, 0))

    def test_hint(self):
        self.assertEqual(parse_time_answer("아침에요"), "morning")
        self.assertEqual(parse_time_answer("점심 먹고"), "noon")
        self.assertEqual(parse_time_answer("저녁에"), "evening")
        self.assertEqual(parse_time_answer("자기 전에 먹어"), "bedtime")

    def test_unknown_and_unclear(self):
        self.assertEqual(parse_time_answer("아직 몰라요"), UNKNOWN_TIME)
        self.assertIsNone(parse_time_answer("치과는 무서워"))
        self.assertIsNone(parse_time_answer("30시"))


class SpeechTest(unittest.TestCase):
    def test_describe(self):
        d = TodoDraft("appointment", "치과 예약", "…", date=dt.date(2026, 11, 25), time=dt.time(15, 30))
        self.assertEqual(speech.confirm_question(d, TODAY), "내일 오후 3시 반 치과 예약, 등록해 드릴까요?")
        m = TodoDraft("medication", "혈압약", "…", time_hint="morning", repeat=Repeat("daily"))
        self.assertEqual(speech.describe(m, TODAY), "매일 아침 혈압약")
        w = TodoDraft("task", "수영", "…", time=dt.time(9, 0), repeat=Repeat("weekly", ("MON", "THU")))
        self.assertEqual(speech.describe(w, TODAY), "매주 월·목요일 오전 9시 수영")
        far = TodoDraft("task", "관리비 내기", "…", date=dt.date(2026, 11, 27))
        self.assertEqual(speech.describe(far, TODAY), "11월 27일 금요일 관리비 내기")

    def test_time_phrase(self):
        self.assertEqual(speech.time_phrase(dt.time(0, 0)), "밤 12시")
        self.assertEqual(speech.time_phrase(dt.time(12, 0)), "낮 12시")
        self.assertEqual(speech.time_phrase(dt.time(9, 5)), "오전 9시 5분")
        self.assertEqual(speech.time_phrase(dt.time(3, 30)), "새벽 3시 반")
        self.assertEqual(speech.time_phrase(dt.time(6, 0)), "오전 6시")

    def test_topic_particle(self):
        self.assertEqual(speech.topic("치과 예약"), "치과 예약은")
        self.assertEqual(speech.topic("관리비 내기"), "관리비 내기는")
        self.assertEqual(speech.ask_time_question(TodoDraft("task", "은행", "…", date=TODAY)),
                         "은행은 몇 시로 알려 드릴까요?")

    def test_registered_with_hint_says_actual_time(self):
        m = TodoDraft("medication", "혈압약", "…", time_hint="morning", repeat=Repeat("daily"))
        self.assertEqual(speech.registered(m, TODAY, "2026-11-25T08:00:00+09:00", reminder=True),
                         "매일 아침 혈압약, 등록해 두었어요. 오전 8시에 알려 드릴게요.")
        # B가 UTC로 보내도 한국 시간으로 읽음
        self.assertEqual(speech.registered(m, TODAY, "2026-11-24T23:00:00+00:00", reminder=True),
                         "매일 아침 혈압약, 등록해 두었어요. 오전 8시에 알려 드릴게요.")
        self.assertEqual(speech.registered(m, TODAY, None),
                         "매일 아침 혈압약, 등록해 두었어요. 시간을 몰라서 알림은 따로 드리지 않을게요.")

    def test_registered_without_reminder_does_not_promise(self):
        # B가 폰으로 알림을 못 보내면(reminder false) "알려 드릴게요"라고 하지 않음 (명세 1, #96 리뷰)
        m = TodoDraft("medication", "혈압약", "…", time_hint="morning", repeat=Repeat("daily"))
        self.assertEqual(speech.registered(m, TODAY, "2026-11-25T08:00:00+09:00", reminder=False),
                         "매일 아침 혈압약, 등록해 두었어요. 알림은 아직 준비 중이라 소리로 알려 드리지 못해요.")
        exact = TodoDraft("appointment", "치과 예약", "…", date=TODAY, time=dt.time(15, 30))
        self.assertEqual(speech.registered(exact, TODAY, "2026-11-24T15:30:00+09:00", reminder=False),
                         f"{speech.describe(exact, TODAY)}, 등록해 두었어요. 알림은 아직 준비 중이라 소리로 알려 드리지 못해요.")
        self.assertNotIn("알려 드릴게요", speech.registered(m, TODAY, "2026-11-25T08:00:00+09:00"))  # 기본은 false


if __name__ == "__main__":
    unittest.main()
