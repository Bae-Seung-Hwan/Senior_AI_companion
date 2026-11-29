"""어르신의 말 한 마디를 차례로 처리한다 (어르신 한 분에 TurnRouter 하나).

1. **안전 감지** (사기·응급, #25·#26): 사용량 제한과 상관없이 **항상 먼저** 돈다 (명세 6, 이슈 #24)
2. **사용량** (#24, 명세 6): 새 대화면 B에 확인하고 기록. 오늘 한도를 다 썼으면 따뜻하게 마무리
3. **할 일** (#22, 명세 1)
4. 셋 다 답하지 않으면 Turn.reply가 None → 일반 대화(LLM 대화 API, #21)가 답한다

대화가 바뀌면(10분 이상 말이 없다가 다시 말함) 대화마다 만드는 안전·할 일 흐름을 새로 만든다.
그때 앞 대화에서 대답을 기다리던 경고는 무응답(no_response)으로 마무리한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .usage import speech as usage_speech
from .usage.gate import CLOSED, NO_ACCOUNT, Conversation, UsageGate

log = logging.getLogger(__name__)

SAFETY = "safety"
USAGE = "usage"
TODOS = "todos"


@dataclass(frozen=True)
class Turn:
    reply: str | None          # None이면 일반 대화가 답한다
    handled_by: str | None     # safety / usage / todos / None
    conversation_id: str
    action: str | None = None  # 앱이 걸 전화 (call_119 / call_guardian / call_109)


class TurnRouter:
    def __init__(self, *, usage: UsageGate, make_safety, make_todos=None):
        """make_safety(conversation_id) → SafetyConversation, make_todos(conversation_id) → TodoConversation."""
        self.usage = usage
        self.make_safety = make_safety
        self.make_todos = make_todos
        self.safety = None
        self.todos = None
        self.conversation: Conversation | None = None

    def handle(self, text: str, message_id: str | None = None) -> Turn:
        conv, is_new = self.usage.next_turn()  # 네트워크 없음: 안전 감지가 사용량 확인을 기다리지 않게
        if is_new:
            self._start(conv)

        said = self.safety.handle(text, message_id)
        action, self.safety.action = self.safety.action, None
        if said is not None:
            # 사기·응급 경고와 그 대답은 횟수에 세지 않는다 (명세 6 "세지 않는 것")
            return Turn(said, SAFETY, conv.conversation_id, action)

        admission = self.usage.admit(conv)
        if admission == NO_ACCOUNT:
            return Turn(usage_speech.unavailable_account(), USAGE, conv.conversation_id, action)
        if admission == CLOSED:
            line = usage_speech.closing_again() if conv.closing_said else usage_speech.closing()
            conv.closing_said = True
            return Turn(line, USAGE, conv.conversation_id, action)

        if self.todos is not None:
            said = self.todos.handle(text, message_id)
            if said is not None:
                return Turn(said, TODOS, conv.conversation_id, action)
        return Turn(None, None, conv.conversation_id, action)

    def _start(self, conv: Conversation):
        if self.safety is not None:
            self.safety.expire()  # 10분 넘게 대답이 없었으니 무응답으로 보냄
            self.safety.flush()
        self.conversation = conv
        self.safety = self.make_safety(conv.conversation_id)
        self.todos = self.make_todos(conv.conversation_id) if self.make_todos else None
