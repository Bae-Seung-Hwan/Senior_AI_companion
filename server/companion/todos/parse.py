"""확인 질문에 대한 어르신의 짧은 대답을 읽는다 ("네", "아니요", "세 시 반", "아침에").

LLM을 다시 부르지 않고 규칙으로 처리한다. 대답이 짧고, 지연을 줄이고, 결과를 테스트로 고정하기 위해서다.
알아듣지 못하면 None을 돌려주고, 흐름(flow.py) 쪽에서 한 번 더 묻거나 넘어간다.
"""

from __future__ import annotations

import datetime as dt
import re

YES = "yes"
NO = "no"
UNKNOWN_TIME = "unknown"

# 거절을 먼저 본다. 헷갈리면 거절 쪽으로 (동의한 뒤에만 등록하는 게 원칙이라, 잘못 거절하는 편이 덜 위험)
# "괜찮아요"는 보통 사양하는 뜻
_NO_PHRASES = ("아니", "아뇨", "안 해", "안해", "안 할", "안할", "안 돼", "안돼", "하지 마", "하지마",
               "지 마", "지마", "말아", "말고", "됐어", "됐습니다", "됐다", "됐고", "싫어", "싫다", "필요 없", "필요없",
               "괜찮아", "괜찮습니다", "그만", "나중에", "취소")
# 부탁하는 말투. 물음표가 붙어도 동의로 본다 ("등록해 줄래?"). "그래?", "맞아?"는 되묻는 말이라 넣지 않는다
_REQUEST = r"등록해|해 ?줘|해 ?주|해 ?줄래|알려 ?줘|알려 ?주|알려 ?줄래|부탁"
_REQUEST_PATTERNS = re.compile(_REQUEST)
_YES_PATTERNS = re.compile(r"그래(?!도)|좋아|좋습니다|좋지|그렇게|맞아|맞습니다|그럼요|" + _REQUEST)
# 물음표와 함께 쓰면 부탁이 아니라 되묻는 말 ("뭐 해 줘?", "왜 등록해?", "언제 알려 줘?")
_QUESTION_WORDS = re.compile(r"(?:^|\s)(?:뭐|뭘|뭔|왜|누가|누구|언제|어디|어떻게|무슨|몇)")
# 시각이 들어 있어도 바로잡기가 아니라 분명한 거절 ("아니요, 세 시엔 다른 일 있어서 안 가요").
# "아니"·"말고"는 "아니 네 시야", "세 시 말고 네 시"처럼 바로잡을 때도 써서 넣지 않는다
_REFUSALS = ("안 해", "안해", "안 할", "안할", "안 돼", "안돼", "하지 마", "하지마", "됐어", "됐습니다", "싫어", "싫다",
             "필요 없", "필요없", "괜찮아", "괜찮습니다", "그만", "취소", "안 가", "안가", "못 가", "못가")
# "네네", "예예", "응응"처럼 겹쳐 말해도 동의
_YES_FIRST_WORD = re.compile(r"(?:네|예|응|어|넹|넵|그럼)+")
# 거절이 아닌 "말고"·"지 마" ("잊지 말고 꼭 알려 줘"). 거절 표현을 찾기 전에 지운다
_NOT_REFUSAL = ("잊지 말", "잊지 마", "까먹지 말", "까먹지 마", "빼먹지 말", "빼먹지 마")
# 못 들어서 되묻는 말. STT가 물음표를 빼먹을 수 있어서 낱말로도 본다
_ASKING_BACK = ("뭐라고", "뭐라구", "뭐라 했", "뭐라 하", "다시 말", "다시 한", "다시 얘기", "다시 이야기",
                "못 들", "못들", "안 들", "안들", "잘 안 들", "뭐요", "뭐예요", "뭐에요", "무슨 말")


def _normalize(text: str) -> str:
    return re.sub(r"[.,!?~…]+", " ", text).strip()


def _asking_back_words(text: str) -> bool:
    return any(w in _normalize(text) for w in _ASKING_BACK)


def is_asking_back(text: str) -> bool:
    """"네?", "예? 뭐라고요?"처럼 못 들어서 되묻는 말인지. 이런 대답은 동의로 보지 않는다.

    "뭐라고", "못 들" 같은 낱말은 늘 되묻기. 물음표가 있으면 "등록해 줄래?"처럼 **부탁하는 말투만** 동의로 보고
    (STT가 말끝을 올리면 물음표를 붙임) "그래?", "맞아?", "오후 일곱 시 맞아?", "뭐 해 줘?"는 되묻기로 본다.
    헷갈리면 등록하지 않는다 (명세 1: 동의한 뒤에만 호출).
    """
    if _asking_back_words(text):
        return True
    if "?" not in text and "？" not in text:
        return False
    t = _normalize(text)
    return not _REQUEST_PATTERNS.search(t) or bool(_QUESTION_WORDS.search(t))


# 네/아니요 말고 다른 말을 이어 붙였다는 표시 ("네, 그리고 모레 은행도", "아니, 대신 은행은 가야 해")
_MORE_WORDS = ("그리고", "또", "대신", "근데", "그런데", "참")


def says_more(text: str) -> bool:
    """네/아니요 대답에 다른 말(새 할 일일 수 있음)을 붙였는지. "네" 한 마디마다 추출기를 부르지 않으려고 쓴다."""
    words = _normalize(text).split()
    return len(words) > 3 or any(w in _MORE_WORDS or w.startswith(("그리고", "대신")) for w in words)


def refuses(text: str) -> bool:
    """시각을 말했어도 바로잡기가 아니라 분명히 거절하는 말인지."""
    t = _normalize(text)
    for phrase in _NOT_REFUSAL:
        t = t.replace(phrase, " ")
    return any(p in t for p in _REFUSALS)


def parse_yes_no(text: str) -> str | None:
    t = _normalize(text)
    if not t:
        return None
    if _asking_back_words(text):
        return None  # "아니 뭐라고요?"의 "아니"는 감탄사 → 거절보다 먼저 보고 다시 읽어 드림
    for phrase in _NOT_REFUSAL:
        t = t.replace(phrase, " ")
    if any(p in t for p in _NO_PHRASES):
        return NO
    if is_asking_back(text):
        return None  # "네?"는 동의가 아니라 못 들었다는 뜻 → 다시 읽어 드림
    if _STARTS_WITH_NE_SI.match(text) and not _TIME_RE.search(t):
        return None  # "네 시…"인데 시각으로 못 읽음 → 바로잡으려던 말일 수 있어 다시 읽어 드림
    words = t.split()
    if (words and _YES_FIRST_WORD.fullmatch(words[0])) or _YES_PATTERNS.search(t):
        return YES
    return None


# --- 시각 ---

_NATIVE_HOURS = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7,
                 "여덟": 8, "아홉": 9, "열": 10, "열한": 11, "열두": 12}
_SINO = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}

_HOUR = "|".join(sorted(_NATIVE_HOURS, key=len, reverse=True))
# "시" 뒤에 붙어 시각이 아닌 다른 낱말이 되는 것만 뺀다 ("두 시간", "네, 시키는 대로", "시작", "시장", "시계").
# 허용 목록으로 두면 "네 시죠", "네 시였어"처럼 목록에 없는 어미가 붙을 때 시각을 놓치고 "네"가 동의로 읽힌다
_NOT_TIME_AFTER_SI = r"간|키|켜|킨|작|장|계|청|골|험|합|원|내|댁|집|식|설|어머|아버|금치"
_TIME_RE = re.compile(
    rf"(?P<period>오전|오후|아침|낮|점심|저녁|밤|새벽)?\s*"
    rf"(?P<hour>\d{{1,2}}|{_HOUR})\s*시(?!{_NOT_TIME_AFTER_SI})"
    rf"(?:\s*(?P<half>반)|\s*(?P<minute>\d{{1,2}}|[가-힣]{{1,5}})\s*분)?"
)
# 쉼표 없이 "네 시…"로 시작하는 말. 시각으로 읽지 못했으면 "네"만 보고 동의로 보지 않는다
_STARTS_WITH_NE_SI = re.compile(r"\s*네\s*시")

_NATIVE_TENS = {"열": 10, "스물": 20, "서른": 30, "마흔": 40, "쉰": 50}
_NATIVE_ONES = {"한": 1, "하나": 1, "두": 2, "둘": 2, "세": 3, "셋": 3, "네": 4, "넷": 4,
                "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}

_HINTS = (
    ("bedtime", ("자기 전", "자기전", "잘 때", "잘때", "주무시기 전", "취침")),
    ("morning", ("아침",)),
    ("noon", ("점심", "낮에")),
    ("evening", ("저녁",)),
)
_UNKNOWN = ("몰라", "모르겠", "아직", "안 정", "안정해", "미정", "글쎄")


def _sino_number(s: str) -> int | None:
    """십, 이십, 삼십오 같은 한자어 수 (0~59)."""
    if s.isdigit():
        return int(s)
    if "십" in s:
        tens, _, ones = s.partition("십")
        value = (_SINO.get(tens, 0) if tens else 1) * 10
        if tens and tens not in _SINO:
            return None
        if ones:
            if ones not in _SINO:
                return None
            value += _SINO[ones]
        return value
    return _SINO.get(s)


def _native_number(s: str) -> int | None:
    """다섯, 열다섯, 스물 같은 고유어 수 (1~59)."""
    for word, tens in _NATIVE_TENS.items():
        if s.startswith(word):
            rest = s[len(word):]
            if not rest:
                return tens
            return tens + _NATIVE_ONES[rest] if rest in _NATIVE_ONES else None
    return _NATIVE_ONES.get(s)


def _minute_number(s: str) -> int | None:
    value = _sino_number(s)
    if value is None:
        value = _native_number(s)
    return value


def instead_part(text: str) -> str:
    """"세 시 말고 네 시"처럼 "말고" 뒤에 시각이 있으면 그 뒤만. 아니면 그대로."""
    if "말고" in text:
        tail = text.rsplit("말고", 1)[1]
        if _TIME_RE.search(_normalize(tail)):
            return tail
    return text


def time_mentions(text: str) -> int:
    """말에 든 시각의 수 ("일곱 시 말고 여덟 시" → 2)."""
    return len(_TIME_RE.findall(_normalize(text)))


def says_am_pm(text: str) -> bool:
    """시각에 오전·오후(아침·저녁·밤 같은 때 낱말 포함)를 붙여 말했는지. "일곱 시"만 말하면 False."""
    m = _TIME_RE.search(_normalize(text))
    return bool(m and m.group("period"))


def parse_time_answer(text: str) -> dt.time | str | None:
    """"몇 시로 알려 드릴까요?"에 대한 대답.

    돌려주는 값: dt.time (정확한 시각) / time_hint 문자열 / UNKNOWN_TIME ("몰라요") / None (알아듣지 못함)
    """
    t = _normalize(text)
    m = _TIME_RE.search(t)
    if m:
        raw_hour = m.group("hour")
        hour = int(raw_hour) if raw_hour.isdigit() else _NATIVE_HOURS[raw_hour]
        minute = 30 if m.group("half") else 0
        if m.group("minute"):
            parsed = _minute_number(m.group("minute"))
            if parsed is None or parsed > 59:
                return None  # 분을 말했는데 못 읽음 → 정각으로 바꾸지 않고 못 알아들은 것으로
            minute = parsed
        period = m.group("period")
        if hour > 24:
            return None
        if hour == 24:
            hour = 0
        elif period == "밤" and 1 <= hour <= 5:
            pass  # "밤 두 시"는 새벽 2시
        elif period in ("오후", "저녁", "밤") and hour < 12:
            hour += 12
        elif period in ("오전", "아침", "새벽", "밤") and hour == 12:  # 밤 12시 = 자정
            hour = 0
        elif period in ("낮", "점심") and 1 <= hour <= 6:
            hour += 12  # 낮 2시, 점심 1시
        elif period is None and 1 <= hour <= 6:
            hour += 12  # 오전·오후를 말하지 않은 1~6시는 오후로 봄. 확인 질문에서 "오후 3시"로 다시 읽어 드림
        return dt.time(hour, minute)

    for hint, words in _HINTS:
        if any(w in t for w in words):
            return hint
    if any(w in t for w in _UNKNOWN):
        return UNKNOWN_TIME
    return None
