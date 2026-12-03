"""최근 대화에서 어르신께 맞는 활동을 떠올린다 (Claude, 구조화 출력).

"요즘 무릎이 아파" → 수중 걷기처럼 몸 상태·기분·취미를 보고 활동 2~3개와 들려 드릴 말을 만든다.
모임 정보(시각·장소·자리)는 여기서 쓰지 않는다. 틀린 사실을 말하지 않게 B 응답으로 speech.py가 붙인다.
모델은 대화와 같은 Claude Haiku 5.5 (음성 스택 조사 docs/research/voice-stack.md의 잠정 결론).
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass

from ..llm import LLMCallError, LLMOutputError, call_json, voice_client

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-5-5"
KINDS = ("health", "mood", "hobby", "weather", "daily")
MAX_IDEAS = 3
MAX_ACTIVITY = 20  # 명세 5 hobby 쿼리로도 쓰므로 짧은 이름

KOREAN_WEEKDAYS = "월화수목금토일"

SYSTEM_PROMPT = """어르신과 AI 말벗이 최근 나눈 대화에서 어르신이 한 말을 읽고, 어르신께 권할 만한 활동을 2~3개 골라 JSON으로만 답합니다.
추천은 앱 홈 화면 카드에 보이고, 소리 내어 읽어 드립니다.

고르는 기준:
- 어르신이 말한 몸 상태·기분·취미·생활에 맞춥니다 ("요즘 무릎이 아파" → 무릎에 무리가 덜 가는 "수중 걷기", "적적해" → 사람을 만나는 "노래교실")
- 어르신 나이에 맞게 무리하지 않는 활동만. 몸이 아프다고 했으면 더 가볍게
- 대화에 나온 취미가 있으면 그 취미도 좋습니다
- 대화가 거의 없으면 산책, 스트레칭처럼 누구에게나 무난한 활동

권하지 않는 것:
- 돈이 드는 것을 권하거나 금액을 말하는 것, 종교·정치 활동
- 병원·약·치료 (활동 추천이지 건강 상담이 아닙니다)
- 어르신이 싫다고 했거나 그만뒀다고 한 활동

필드 규칙:
- activity: 짧은 명사형 활동 이름 ("수중 걷기", "노래교실", "산책", "바둑"). 20자 이내. "모임"·"교실 모임"을 붙이지 않습니다 ("바둑 모임" X → "바둑" O)
- kind: 무엇에 맞춘 추천인지. health(몸 상태) / mood(기분) / hobby(취미) / weather(날씨) / daily(그 밖)
- say: 어르신께 들려 드릴 말 1~2문장. 따뜻한 존댓말, "~해 보시는 건 어떠세요?"처럼 권하는 말투
  - **건강 효과나 몸에 미치는 영향을 말하지 않습니다**: "무릎 치료에 좋아요", "통증이 줄어요", "무릎에 부담이 덜해요", "관절에 좋아요", "건강해지세요" X → "물속에서 천천히 걷는 활동이에요" O
  - 진단처럼 들리는 말(병명, "증상", "진단", "치매", "우울증" 등)을 쓰지 않습니다
  - 몸의 부위나 몸 상태를 말하지 않습니다 ("무릎이 아프시니까", "허리에 무리가 없게" X). 활동이 어떤 것인지만 말합니다
  - 모임의 날짜·장소·인원은 쓰지 않습니다 (시스템이 따로 붙입니다)
- meetup_hobby: 이 활동으로 동네 모임을 찾을 때 쓸 이름 (보통 activity와 같음). 혼자 하는 활동이면 null.
  몸 상태나 기분 낱말은 넣지 않습니다 ("무릎 걷기" X)"""

IDEA_SCHEMA = {
    "type": "object",
    "properties": {
        "ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "activity": {"type": "string"},
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "say": {"type": "string"},
                    "meetup_hobby": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                },
                "required": ["activity", "kind", "say", "meetup_hobby"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["ideas"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Idea:
    activity: str
    kind: str
    say: str
    meetup_hobby: str | None


class IdeaError(Exception):
    """API 오류. 활동 추천 없이 모임만 추천한다."""


def build_user_message(lines: list[tuple[dt.date, str]], today: dt.date, weather: str | None = None) -> str:
    out = [f"오늘: {today.isoformat()} ({KOREAN_WEEKDAYS[today.weekday()]}요일)"]
    if weather:
        out.append(f"오늘 날씨: {weather}")  # 날씨 API(#32)가 붙으면 채움
    if lines:
        out.append("최근 며칠 어르신이 한 말 (오래된 것부터):")
        out.extend(f"- [{day.month}/{day.day}] {' '.join(text.split())}" for day, text in lines)
    else:
        out.append("최근 대화가 없습니다.")
    return "\n".join(out)


def _short(text) -> str:
    return " ".join(str(text or "").split())


def _without_meetup(text) -> str:
    """"바둑 모임" → "바둑". 모임 검색(명세 5 hobby)은 모임의 취미 이름과 글자가 같아야 맞기 때문이다."""
    name = _short(text)
    stripped = re.sub(r"\s*모임$", "", name)
    return stripped or name


def to_ideas(raw_items) -> list[Idea]:
    ideas, seen = [], set()
    for raw in raw_items if isinstance(raw_items, list) else ():
        if not isinstance(raw, dict):
            continue
        activity, say = _without_meetup(raw.get("activity")), _short(raw.get("say"))
        kind = raw.get("kind") if raw.get("kind") in KINDS else "daily"
        hobby = _without_meetup(raw.get("meetup_hobby")) or None
        if not activity or len(activity) > MAX_ACTIVITY or not say or activity in seen:
            continue
        if hobby is not None and len(hobby) > MAX_ACTIVITY:
            hobby = None
        seen.add(activity)
        ideas.append(Idea(activity, kind, say, hobby))
        if len(ideas) == MAX_IDEAS:
            break
    return ideas


class ClaudeIdeaMaker:
    def __init__(self, client=None, model: str = DEFAULT_MODEL, effort: str = "medium", api_errors=None):
        self.client, self.api_errors = voice_client(client, api_errors)
        self.model = model
        self.effort = effort  # 대화 턴 밖이고 건강 효과를 말하지 않는 판단이 필요해서 medium

    def ideas(self, lines: list[tuple[dt.date, str]], today: dt.date, weather: str | None = None) -> list[Idea]:
        try:
            raw = call_json(self.client, self.api_errors, model=self.model, system=SYSTEM_PROMPT,
                            content=build_user_message(lines, today, weather), schema=IDEA_SCHEMA, effort=self.effort)
        except LLMCallError as e:  # 대화 원문·건강 이야기는 로그에 남기지 않는다
            log.warning("활동 추천 API 오류: %s", e)
            raise IdeaError(str(e)) from e
        except LLMOutputError as e:
            log.warning("활동 추천 결과를 쓸 수 없음: %s", e)
            return []
        return to_ideas(raw.get("ideas"))
