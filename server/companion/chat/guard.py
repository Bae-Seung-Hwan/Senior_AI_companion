"""말벗 답변 검사 (#21): 의료 표현 금지, 음성으로 읽기 좋게 다듬기.

답변은 TTS로 바로 읽히므로 검사를 통과한 문장만 내보낸다 (흐름: engine.py).
하루 요약의 검사(reports/guard.py)와 달리 대화에서는 "병원에 가 보세요" 같은 권유는 허용한다 (페르소나 규칙).
막는 것은 **진단처럼 들리는 말**이다. 어르신이 이미 아는 병("당뇨약", "혈압")은 막지 않는다.
"""

from __future__ import annotations

import re

# 진단·병명처럼 들리는 말 (기획서 "의료 표현 금지", 이슈 #21 예시 "치매", "진단", "보청기")
BANNED = (
    "치매", "알츠하이머", "인지장애", "인지 장애", "인지 기능", "인지기능", "경도인지",
    "우울증", "불면증", "공황", "파킨슨", "뇌졸중", "중풍",
    "진단", "증상", "질환", "병명", "처방", "보청기", "난청", "의심됩니다", "의심돼요",
)

# 마크다운 강조·제목·코드 표시만 지운다. "2~3분"의 ~처럼 뜻이 있는 기호는 남긴다
_MARKDOWN = re.compile(r"\*+|`+|^\s*#+\s*", re.MULTILINE)
# 머리표 뒤에는 띄어쓰기가 있어야 한다: "36.5도"의 "36.", "-5도"의 "-"는 숫자의 일부
_LIST_HEAD = re.compile(r"^\s*(?:[•·]|(?:-|\d+[.)])(?=\s))\s*", re.MULTILINE)
# 이모지·기호 (TTS가 이상하게 읽음)
_SYMBOLS = re.compile("[\U0001f000-\U0001faff☀-➿️]")
_SPACES = re.compile(r"\s+")


def banned_words(text: str) -> list[str]:
    return [w for w in BANNED if w in text]


def for_voice(text: str) -> str:
    """목록 머리표·마크다운·이모지를 지우고 한 줄로. 말 내용은 바꾸지 않는다."""
    text = _LIST_HEAD.sub("", text)
    text = _MARKDOWN.sub("", text)
    text = _SYMBOLS.sub("", text)
    return _SPACES.sub(" ", text).strip()
