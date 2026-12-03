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
_REFUSALS = ("안 해", "안해", "안 할", "안할", "안 돼", "안돼", "하지 마", "하지마", "싫어", "싫다",
             "필요 없", "필요없", "그만", "취소", "안 가", "안가", "못 가", "못가")
# 시각과 함께 쓰면 거절이 아니라 그 시각이 좋다는 뜻일 수 있는 말 ("네 시가 괜찮아", "네 시면 됐어")
_SOFT_REFUSALS = ("됐어", "됐습니다", "괜찮아", "괜찮습니다")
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
# 새 할 일에 흔히 붙는 말: 날짜 낱말, "은행도"처럼 "도"로 덧붙이기, "가야 해"처럼 해야 할 일
_MORE_PATTERNS = re.compile(
    r"오늘|내일|모레|글피|매일|매주|주말|다음 ?주|요일|\d+ ?일"
    r"|(?<!그래)(?<!정)[가-힣]{2,}도(?:\s|$)|야 ?(?:해|돼|되|하|겠)"
)
# 동의·거절·공손한 말인 낱말. 할 일 내용이 아니다 ("네 그렇게 해 주세요"). 낱말 전체로 맞춰 본다 ("예약", "응급실"은 내용)
_FILLER = re.compile(
    r"(?:네|예|응|어|넹|넵|그럼)+(?:요)?|그래\w*|좋\w*|그렇\w*|맞\w*|해|해요|해줘|해주세요|줘|줘요|주세요|주시\w*"
    r"|고마\w*|고맙\w*|감사\w*|부탁\w*|등록\w*|알려\w*|아니\w*|아뇨|싫\w*|됐\w*|괜찮\w*|돼|돼요|되지|할게요?"
)
_DATE_WORDS = ("오늘", "내일", "모레", "글피", "매일", "매주")


def says_more(text: str, known: str = "") -> bool:
    """네/아니요 대답에 다른 말(새 할 일일 수 있음)을 붙였는지. "네" 한 마디마다 추출기를 부르지 않으려고 쓴다.

    known: 지금 확인 중인 할 일을 읽은 말. "네, 저녁 혈압약 맞아요"처럼 그 할 일을 되풀이한 낱말은 새 말로 치지 않는다.
    단순히 낱말 수로 보면 "네 그렇게 해 주세요"처럼 공손하게 길게 하신 동의마다 추출기를 불러 대답이 늦어진다.
    """
    words = _normalize(text).split()
    if any(w in _MORE_WORDS or w.startswith(("그리고", "대신")) for w in words):
        return True
    known_words = set(_normalize(known).split())
    rest = [w for w in words
            if not (_FILLER.fullmatch(w) or (w in known_words and not w.startswith(_DATE_WORDS)))]
    return len(rest) >= 2 or bool(_MORE_PATTERNS.search(" ".join(rest)))


def _without_soft_after_time(t: str) -> str:
    """"네 시가 괜찮아", "네 시면 됐어"처럼 시각 **뒤에** 온 "괜찮아"·"됐어"는 거절이 아니라 그 시각이 좋다는 뜻이라 지운다.
    "아니 됐어, 일곱 시엔 바빠"처럼 시각보다 앞에 오면 그대로 거절."""
    m = _TIME_RE.search(t)
    if not m:
        return t
    tail = t[m.end():]
    for p in _SOFT_REFUSALS:
        tail = tail.replace(p, " ")
    return t[:m.end()] + tail


def _without_not_refusal(t: str) -> str:
    for phrase in _NOT_REFUSAL:
        t = t.replace(phrase, " ")
    return t


def refuses(text: str) -> bool:
    """시각을 말했어도 바로잡기가 아니라 분명히 거절하는 말인지."""
    t = _without_soft_after_time(_without_not_refusal(_normalize(text)))
    return any(p in t for p in _REFUSALS) or any(p in t for p in _SOFT_REFUSALS)


def parse_yes_no(text: str) -> str | None:
    t = _normalize(text)
    if not t:
        return None
    if _asking_back_words(text):
        return None  # "아니 뭐라고요?"의 "아니"는 감탄사 → 거절보다 먼저 보고 다시 읽어 드림
    t = _without_soft_after_time(_without_not_refusal(t))
    if only_time_rejected(text):
        if _STARTS_WITH_NE_SI.match(text):
            return None  # "네 시 말고 …"의 "네"는 대답이 아니라 시각
        t = t.replace("말고", " ")  # "네, 그리고 열 시 말고 내일 은행"의 "말고"는 시각을 두고 한 말이라 거절이 아님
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
_NOT_TIME_AFTER_SI_WORDS = r"키|켜|킨|킬|켰|킵|킴|누|작|장|계|청|골|험|합|원|내|댁|집|식|설|어머|아버|금치"
_NOT_TIME_AFTER_SI = r"간|" + _NOT_TIME_AFTER_SI_WORDS
_TIME_RE = re.compile(
    rf"(?P<period>오전|오후|아침|낮|점심|저녁|밤|새벽)?\s*"
    rf"(?P<hour>\d{{1,2}}|{_HOUR})\s*시(?!{_NOT_TIME_AFTER_SI})"
    rf"(?:\s*(?P<half>반)|\s*(?P<minute>\d{{1,2}}|[가-힣]{{1,5}})\s*분)?"
)
# 쉼표 없이 "네 시…"로 시작하는 말. 시각으로도, 위 낱말("네 시키는 대로")로도 읽지 못했으면 "네"만 보고 동의로 보지 않는다.
# STT는 쉼표를 잘 찍지 않아서 "네 시키는 대로 해"는 동의로 본다. "네 시간 없어"는 동의로 보기 어려워 다시 여쭌다
_STARTS_WITH_NE_SI = re.compile(rf"\s*네\s*시(?!{_NOT_TIME_AFTER_SI_WORDS})")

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
    parts = text.split("말고")
    for i in range(1, len(parts)):
        tail = "말고".join(parts[i:])
        if _TIME_RE.search(_normalize(parts[i])):
            return tail
    return text


def _rejected_time(text: str) -> tuple[str, str] | None:
    """말한 시각이 하나뿐이고 바로 뒤에 "말고"가 붙었으면 (그 시각 부분, "말고" 뒤의 말)."""
    t = _without_not_refusal(_normalize(text))
    m = _TIME_RE.search(t)
    if not m or time_mentions(t) != 1:
        return None
    after = t[m.end():].lstrip()
    for lead in ("말고", "는 말고", "은 말고"):
        if after.startswith(lead):
            return t[:m.end()], after[len(lead):]
    return None


def only_time_rejected(text: str) -> bool:
    """말한 시각이 하나뿐이고 바로 뒤에 "말고"가 붙었는지 ("일곱 시 말고", "열 시는 말고"). 그 시각으로 바꾸자는 말이 아니다."""
    return _rejected_time(text) is not None


def instead_hint(text: str) -> str | None:
    """"네 시 말고 저녁에"처럼 시각을 빼고 대신 대략의 때를 말했으면 그 time_hint."""
    found = _rejected_time(text)
    if found is None:
        return None
    hint = parse_time_answer(found[1])
    return hint if isinstance(hint, str) and hint != UNKNOWN_TIME else None


def drops_time_only(text: str, current: dt.time) -> bool:
    """"아니 일곱 시 말고"처럼 지금 시각(current)을 빼 달라고만 하고 바꿀 때는 말하지 않았는지.

    시각을 하나만 말했고, 그 시각이 지금 시각이고, 바로 뒤에 "말고"가 올 때만. "잊지 말고"는 보지 않는다.
    """
    found = _rejected_time(text)
    if found is None:
        return False
    head, tail = found
    parsed = parse_time_answer(head)
    if not isinstance(parsed, dt.time):
        return False
    same = (parsed.hour % 12, parsed.minute) == (current.hour % 12, current.minute)
    return same and parse_time_answer(tail) in (None, UNKNOWN_TIME)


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
