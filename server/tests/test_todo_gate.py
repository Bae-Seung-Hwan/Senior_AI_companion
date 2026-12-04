"""할 일 추출 문지기 (#94). 할 일 문장은 하나도 놓치면 안 되고, 흔한 일상 대화는 걸러야 한다."""

import unittest

from companion.todos.gate import is_candidate

# 할 일이 있는 말 (테스트·프롬프트에 나오는 말 + 어르신이 할 법한 말). 모두 통과해야 한다
TODO_UTTERANCES = [
    "내일 오후 세 시 반에 치과 예약 있어요",
    "내일 세 시 반 치과",
    "내일 치과",
    "낼 병원 가",
    "모레 은행 가야 해",
    "모레 은행 가는 거 잊으면 안 돼",
    "다음 주 화요일에도 치과 예약 있어",
    "내일 6시에 약 타러 가야 해",
    "혈압약은 매일 아침 먹어야 해요",
    "매일 아침 혈압약",
    "금요일까지 관리비 내야 해",
    "그리고 모레 3시에 병원",
    "네, 그리고 매일 아침 혈압약도 먹어야 해",
    "네, 그리고 모레 은행도 가야 해",
    "네, 그리고 열 시 말고 내일 은행",
    "네, 그리고 내일 오전 열한 시 안과도 가야 돼",
    "내일 오전 11시 안과",
    "자기 전에 수면제 먹어야 돼",
    "매주 월요일 목요일에 복지관 수업 있어",
    "12월 10일에 건강검진 받아야 해",
    "다음 달 초에 딸네 집에 가기로 했어",
    "내일 서울 가요",
    "이틀 뒤에 손주 돌잔치 가야 해",
    "내일 아침 일곱 시에 깨워 줘",
    "오후에 주민센터 가야 돼",
    "토요일에 경로당 모임 있어",
    "일요일마다 교회 가",
]

# 할 일이 없는 흔한 말. 걸러야 Claude를 부르지 않는다
CHAT_UTTERANCES = [
    "안녕하세요, 오늘 날씨가 참 좋네요",
    "아침에 공원에서 좀 걸었어요",
    "무릎이 좀 쑤셔서 오래는 못 걸었어",
    "손주가 다음 주에 시험이래요",
    "요즘 노래교실 다니는 게 제일 재밌어요",
    "점심은 된장찌개 해 먹으려고요",
    "오늘 기분이 좋아요",
    "어제 딸이 전화했어",
    "옛날에는 산에 자주 다녔지",
    "텔레비전 보다가 잠들었어",
    "고마워요",
    "그래요 알겠어요",
    "저녁 뭐 먹을지 모르겠네",
    "요즘 잠이 잘 안 와",
]


class TodoGateTest(unittest.TestCase):
    def test_할_일_문장은_모두_통과(self):
        missed = [u for u in TODO_UTTERANCES if not is_candidate(u)]
        self.assertEqual(missed, [])

    def test_흔한_일상_대화는_거름(self):
        passed = [u for u in CHAT_UTTERANCES if is_candidate(u)]
        self.assertEqual(passed, [])

    def test_바로_앞_말의_때를_봄(self):
        self.assertFalse(is_candidate("치과 가야 하거든"))
        self.assertTrue(is_candidate("치과 가야 하거든", recent=("내일은 좀 바빠",)))
        # 더 앞의 말은 보지 않음 (대화가 이미 넘어감)
        self.assertFalse(is_candidate("치과 가야 하거든", recent=("내일은 좀 바빠", "손주가 왔었어")))

    def test_사기_감지가_받은_말을_사이에_두면_더_앞의_때는_안_봄(self):
        # 대화 측정(voice-stack.md 6장)에서 "다음 주에" → 사기 2마디 → 노래교실 이야기가 통과했던 경우
        u = "요즘 노래교실 다니는 게 제일 재밌어요"
        self.assertFalse(is_candidate(u, recent=("손주가 다음 주에 시험이래요", "가족한테 확인해 볼게요")))

    def test_할_일다운_말이_없으면_앞_말에_때가_있어도_거름(self):
        self.assertFalse(is_candidate("그냥 집에 있으려고", recent=("내일은 좀 바빠",)))


if __name__ == "__main__":
    unittest.main()
