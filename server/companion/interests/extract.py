"""대화 하나에서 어르신의 취미·관심사를 뽑는다 (Claude, 구조화 출력).

명세 2 "관심사로 보는 것"과 **같은 기준**을 프롬프트에 둔다 (명세가 바뀌면 여기도 같이 바꾼다).
대화가 끝난 뒤 한 번 부르므로 어르신을 기다리게 하지 않는다. 모델은 할 일 추출과 같은 Claude Haiku 5.5
(음성 스택 조사 docs/research/voice-stack.md의 잠정 결론).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ..llm import LLMCallError, LLMOutputError, call_json, voice_client

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-5-5"
MAX_NAME = 20       # 명세 2 interests[].name 1~20자
MAX_PER_REQUEST = 5  # 명세 2 interests 1~5개 (임시)

SYSTEM_PROMPT = """어르신이 한 대화에서 어르신이 **지금 즐기는 취미·활동**을 찾아 JSON으로만 답합니다.
찾은 것은 어르신 프로필에 저장되어 비슷한 취미 모임을 추천하는 데 쓰입니다.

넣는 것: 등산, 서예, 텃밭 가꾸기, 노래교실, 바둑, 수영, 그림처럼 어르신이 요즘 하거나 즐기는 활동

넣지 않는 것 (interests를 비움):
- 장소 ("치과", "복지관", "공원")
- 가족·사람 ("딸", "손주", "친구")
- 일정·할 일 ("병원 예약", "은행 가기")
- 돈 ("용돈", "연금")
- 건강·치료 ("물리치료", "혈압약", "재활 운동")
- 종교·정치 ("교회", "성당", "절", "선거"). 민감정보라 저장하지 않습니다
- 예전에 하던 취미 ("젊을 때 낚시 많이 했지"). 지금 하는 것만 넣습니다
- 해 보고 싶다는 바람만 있는 것 ("언젠가 배워 보고 싶어")
- 싫어하거나 그만둔 것 ("요즘은 등산 안 해")
- 다른 사람의 취미 ("손주는 축구를 좋아해")

필드 규칙:
- name: 짧은 명사형 ("등산 다니기" X → "등산" O, "그림 그리기" → "그림"). 20자 이내
- utterance: 그 취미가 나온 어르신의 말 번호 (아래 목록의 번호)
- 같은 취미는 한 번만"""

INTEREST_SCHEMA = {
    "type": "object",
    "properties": {
        "interests": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "utterance": {"type": "integer", "description": "어르신의 말 번호"},
                },
                "required": ["name", "utterance"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["interests"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Heard:
    """대화 중 어르신이 한 말 하나."""
    text: str
    message_id: str | None


@dataclass(frozen=True)
class Interest:
    name: str
    original_text: str      # 어르신이 실제로 한 말 (명세 2. B는 로그에 남기지 않음)
    message_id: str | None

    def to_request_item(self, conversation_id: str) -> dict:
        return {"name": self.name, "original_text": self.original_text,
                "source": {"conversation_id": conversation_id, "message_id": self.message_id}}


class ExtractionError(Exception):
    """추출 실패 (API 오류). 이 대화의 관심사는 보내지 않는다 (급하지 않음, 명세 2 "B 장애 시"와 같은 생각)."""


def build_user_message(heard: list[Heard] | tuple[Heard, ...]) -> str:
    lines = ["어르신이 이번 대화에서 한 말:"]
    # 한 말 안의 줄바꿈은 띄어쓰기로: "…\n2. …"가 다른 번호의 말처럼 보여 번호가 어긋나지 않게
    lines.extend(f"{i}. {' '.join(h.text.split())}" for i, h in enumerate(heard, 1))
    return "\n".join(lines)


def to_interests(raw_items, heard: list[Heard] | tuple[Heard, ...]) -> list[Interest]:
    """모델 출력을 검사해서 명세 2 요청에 넣을 수 있는 것만 남긴다. 같은 이름은 한 번, 최대 5개."""
    found: list[Interest] = []
    names = set()
    for raw in raw_items if isinstance(raw_items, list) else ():
        if not isinstance(raw, dict):
            continue
        name = " ".join(str(raw.get("name") or "").split())  # 앞뒤·겹친 공백 정리 (B도 앞뒤 공백은 지움)
        index = raw.get("utterance")
        if not name or len(name) > MAX_NAME or name in names:
            continue
        if not isinstance(index, int) or isinstance(index, bool) or not 1 <= index <= len(heard):
            continue  # 어느 말에서 나왔는지 모르면 original_text를 채울 수 없음
        said = heard[index - 1]
        names.add(name)
        found.append(Interest(name, said.text, said.message_id))
        if len(found) == MAX_PER_REQUEST:
            break
    return found


class ClaudeInterestExtractor:
    def __init__(self, client=None, model: str = DEFAULT_MODEL, effort: str = "low", api_errors=None):
        self.client, self.api_errors = voice_client(client, api_errors)
        self.model = model
        self.effort = effort

    def extract(self, heard: list[Heard] | tuple[Heard, ...]) -> list[Interest]:
        if not heard:
            return []
        try:
            raw = call_json(self.client, self.api_errors, model=self.model, system=SYSTEM_PROMPT,
                            content=build_user_message(heard), schema=INTEREST_SCHEMA, effort=self.effort)
        except LLMCallError as e:  # 원문은 로그에 남기지 않는다
            log.warning("관심사 추출 API 오류: %s", e)
            raise ExtractionError(str(e)) from e
        except LLMOutputError as e:
            log.warning("관심사 추출 결과를 쓸 수 없음: %s", e)
            return []
        return to_interests(raw.get("interests"), heard)
