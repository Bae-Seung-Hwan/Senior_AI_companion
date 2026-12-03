"""말벗 대화 답변 (#21). 안전·사용량·할 일 흐름이 답하지 않은 말에 Claude가 답한다 (conversation.py 순서).

- 모델: 음성 스택 조사(#17)의 잠정 결론대로 Claude Haiku 5.5 (가장 빠르고 쌈). effort는 low (대화는 지연이 중요)
- 맥락: 이 대화에서 오간 말 전부(다른 기능이 한 말 포함) + 호칭·날짜·오늘 앞선 대화 몇 마디 (persona.py)
- 답을 TTS로 바로 읽으므로 **검사를 통과한 문장만** 내보낸다. 의료 표현이 있으면 한 번 다시 쓰게 하고,
  그래도 있거나 API가 실패하면 미리 정한 짧은 말로 답한다 (guard.py)
- 스트리밍은 쓰지 않는다: 검사 전에 읽기 시작하면 막을 수 없어서. 답이 1~3문장이라 기다림이 짧다.
  음성 연결(#20) 때 문장 단위로 검사하며 읽는 방식을 다시 본다
- 대화 원문은 로그에 남기지 않는다
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

from ..llm import voice_client
from ..users import UserProfile
from . import guard
from .persona import SYSTEM_PROMPT, context_block
from .store import AI, SENIOR

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-5-5"
MAX_HISTORY = 30  # 한 대화에서 보낼 최대 말 수 (오래된 것부터 뺌)

LLM = "llm"
FALLBACK = "fallback"


@dataclass(frozen=True)
class ChatReply:
    text: str
    source: str               # llm / fallback
    problem: str | None = None  # fallback이면 이유 (api_error / refusal / truncated / empty / medical)


def missed() -> str:
    """API가 실패했을 때. 어르신이 다시 말하면 된다."""
    return "죄송해요, 제가 잠깐 말을 놓쳤어요. 다시 한번 말씀해 주시겠어요?"


def listening() -> str:
    """답을 쓸 수 없을 때 (의료 표현이 두 번 나옴, 거절 등). 이야기를 이어 가게 한다."""
    return "그러셨군요. 조금 더 이야기해 주시겠어요?"


def to_messages(history: list[tuple[str, str]], limit: int = MAX_HISTORY) -> list[dict]:
    """(말한 사람, 말) → Messages API 형식. 같은 사람이 이어 말한 것은 합치고, 어르신 말로 시작하게 한다."""
    messages: list[dict] = []
    for speaker, text in history[-limit:]:
        role = "user" if speaker == SENIOR else "assistant"
        if speaker not in (SENIOR, AI) or not text.strip():
            continue
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += "\n" + text
        else:
            messages.append({"role": role, "content": text})
    while messages and messages[0]["role"] != "user":
        messages.pop(0)  # 잘린 뒤 AI 말로 시작하면 빼기
    return messages


class ChatEngine:
    def __init__(self, client=None, model: str = DEFAULT_MODEL, effort: str = "low", api_errors=None,
                 max_tokens: int = 2048):
        self.client, self.api_errors = voice_client(client, api_errors)  # 대화 턴 안이라 짧게 기다림
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens  # 답은 짧지만 생각(thinking)도 이 안에서 쓰므로 넉넉히

    def reply(self, *, history: list[tuple[str, str]], profile: UserProfile, now: dt.datetime,
              earlier_today: list[tuple[str, str]] = ()) -> ChatReply:
        """history의 마지막은 방금 어르신이 한 말."""
        messages = to_messages(history)
        if not messages or messages[-1]["role"] != "user":
            return ChatReply(listening(), FALLBACK, "empty")
        system = [{"type": "text", "text": SYSTEM_PROMPT},
                  {"type": "text", "text": context_block(profile, now, list(earlier_today))}]

        text, problem = self._ask(system, messages)
        if problem is not None:
            return ChatReply(missed() if problem == "api_error" else listening(), FALLBACK, problem)
        found = guard.banned_words(text)
        if found:
            # 원래 답은 다시 보내지 않고, 쓰지 말아야 할 말만 알려 준다 (대화 끝의 system 메시지)
            log.info("말벗 답에 의료 표현이 있어 다시 씀 (%d개)", len(found))
            retry = [*messages, {"role": "system", "content": (
                f"다음 말은 쓰지 말고 답하세요: {', '.join(found)}. 병명이나 진단처럼 들리지 않게, "
                "평소와 다르시면 병원이나 보건소에서 상담해 보시라고 부드럽게 말할 수 있습니다.")}]
            text, problem = self._ask(system, retry)
            if problem is not None or guard.banned_words(text):
                log.warning("말벗 답을 쓸 수 없어 기본 말로 답함 (%s)", problem or "medical")
                return ChatReply(missed() if problem == "api_error" else listening(), FALLBACK,
                                 problem or "medical")
        return ChatReply(text, LLM)

    def _ask(self, system: list[dict], messages: list[dict]) -> tuple[str, str | None]:
        """(다듬은 답, 문제). 문제가 있으면 답은 빈 문자열."""
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=messages,
                output_config={"effort": self.effort},
            )
        except self.api_errors as e:
            log.warning("말벗 API 오류: %s", type(e).__name__)
            return "", "api_error"
        if response.stop_reason == "refusal":
            log.warning("말벗 답 거절 (refusal)")
            return "", "refusal"
        if response.stop_reason == "max_tokens":
            log.warning("말벗 답이 잘림 (max_tokens)")
            return "", "truncated"  # 문장 중간에 끊긴 말을 읽지 않는다
        text = guard.for_voice(" ".join(b.text for b in response.content if b.type == "text"))
        if not text:
            return "", "empty"
        return text, None
