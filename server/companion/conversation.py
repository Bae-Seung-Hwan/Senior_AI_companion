"""어르신의 말 한 마디를 차례로 처리한다 (어르신 한 분에 TurnRouter 하나).

1. **안전 감지** (사기·응급, #25·#26): 사용량 제한과 상관없이 **항상 먼저** 돈다 (명세 6, 이슈 #24)
2. **사용량** (#24, 명세 6): 새 대화면 B에 확인하고 기록. 오늘 한도를 다 썼으면 따뜻하게 마무리
3. **할 일** (#22, 명세 1)
4. 셋 다 답하지 않으면 Turn.reply가 None → 일반 대화(LLM 대화 API, #21)가 답한다

대화가 바뀌면(10분 이상 말이 없다가 다시 말함) 대화마다 만드는 안전·할 일 흐름을 새로 만든다.
앞 대화의 안전 흐름은 버리지 않는다: 대답을 기다리던 경고는 무응답(no_response)으로 마무리하고, B에 못 보낸
알림(4-1)·선택(4-2)은 다시 보낸다. 이 일은 B 호출이라 **새 대화의 첫 마디를 막지 않게 뒤에서**(run_later) 하고,
그래도 못 보낸 것은 retired에 남겨 flush()로 다시 보낸다 (백그라운드 작업에서 부름, 서버 스택 #1 뒤).
"""

from __future__ import annotations

import logging
import threading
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


def _in_background(job):
    threading.Thread(target=job, name="retire-safety", daemon=True).start()


class TurnRouter:
    def __init__(self, *, usage: UsageGate, make_safety, make_todos=None, run_later=_in_background):
        """make_safety(conversation_id) → SafetyConversation, make_todos(conversation_id) → TodoConversation.

        run_later(job): 앞 대화의 안전 흐름 마무리를 돌릴 곳 (기본은 스레드. 테스트는 바로 돌리거나 모아 둠).
        """
        self.usage = usage
        self.make_safety = make_safety
        self.make_todos = make_todos
        self.run_later = run_later
        self.safety = None
        self.todos = None
        self.conversation: Conversation | None = None  # 지금 대화 (service.py가 기록에 씀)
        self.retired: list = []  # 앞 대화의 안전 흐름 중 B에 아직 못 보낸 것이 있는 것
        self._retired_lock = threading.Lock()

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

    def flush(self) -> int:
        """앞 대화들에서 B에 못 보낸 알림·선택을 다시 보낸다. 아직 못 보낸 흐름 수 (백그라운드 작업에서 부름)."""
        with self._retired_lock:
            self.retired = [s for s in self.retired if s.flush() > 0]
            return len(self.retired)

    def _retire(self, safety):
        """앞 대화의 안전 흐름 마무리: 10분 넘게 대답이 없었으니 무응답으로 보내고, 못 보낸 것을 다시 보낸다."""
        with self._retired_lock:
            safety.expire()
            if safety.flush() > 0:
                self.retired.append(safety)  # 버리면 보호자가 끝내 알림을 못 받음
                log.warning("앞 대화의 긴급 알림을 아직 B에 못 보냄, 나중에 다시 보냄")

    def _start(self, conv: Conversation):
        if self.safety is not None:
            old = self.safety
            self.run_later(lambda: self._retire(old))  # 새 대화의 안전 감지를 기다리게 하지 않음
        self.conversation = conv
        self.safety = self.make_safety(conv.conversation_id)
        self.todos = self.make_todos(conv.conversation_id) if self.make_todos else None
