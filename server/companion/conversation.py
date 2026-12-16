"""어르신의 말 한 마디를 차례로 처리한다 (어르신 한 분에 TurnRouter 하나).

1. **안전 감지** (사기·응급, #25·#26): 사용량 제한과 상관없이 **항상 먼저** 돈다 (명세 6, 이슈 #24)
2. **사용량** (#24, 명세 6): 새 대화면 B에 확인하고 기록. 오늘 한도를 다 썼으면 따뜻하게 마무리
3. **할 일** (#22, 명세 1)
4. 셋 다 답하지 않으면 Turn.reply가 None → 일반 대화(LLM 대화 API, #21)가 답한다

사용량을 통과한 말은 **관심사**(#23, 명세 2)용으로 모아 두기만 한다. 대화가 끝나면 한 번에 뽑아서 보낸다.
사기·응급 경고와 그 대답, 마무리 뒤의 말은 모으지 않는다 (민감한 말을 관심사 추출에 보내지 않음).

대화가 바뀌면(10분 이상 말이 없다가 다시 말함) 대화마다 만드는 안전·할 일 흐름을 새로 만든다.
앞 대화의 안전 흐름은 버리지 않는다: 대답을 기다리던 경고는 무응답(no_response)으로 마무리하고, B에 못 보낸
알림(4-1)·선택(4-2)은 다시 보낸다. 이 일은 B 호출이라 **새 대화의 첫 마디를 막지 않게 뒤에서**(run_later) 하고,
그래도 못 보낸 것은 retired에 남긴다. 앞 대화의 관심사도 이때 뒤에서 보낸다.

flush()는 B에 못 보낸 것을 **모두** 다시 보낸다: 지금 대화와 앞 대화들의 긴급 알림·선택(명세 4), 사용량 기록(6-2).
서버가 주기적으로 부른다 (api_server.py). 어르신이 넘어져서 더 말을 못 하셔도 보호자에게 알림이 가야 해서다.
또 10분 넘게 말이 없어 끝난 대화의 관심사를 보낸다 (어르신이 다시 말하지 않으셔도).
"""

from __future__ import annotations

import logging
import threading
import traceback
from dataclasses import dataclass

from .safety.flow import CHOSEN, NO_WARNING
from .todos.flow import UNSEEN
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
    warning: dict | None = None  # 대답을 기다리는 사기·응급 경고 (SafetyConversation.warning, 경고 화면 #27)
    todo_card: dict | None = None    # 대답을 기다리는 할 일 확인 카드 (TodoConversation.card, 앱 T5)
    todo_result: dict | None = None  # 이번 마디에서 끝난 카드와 결과 (TodoConversation.closed)


def _try_flush(flush, what: str) -> int:
    """flush()가 예외로 끝나도 다른 것은 계속 보낸다. 실패하면 못 보낸 것이 있다고 본다(1).

    뒤에서 도는 일(앞 대화 마무리, 관심사 보내기)도 이것으로 감싼다. 예외가 나면 아무도 모르기 때문이다.
    """
    try:
        return flush()
    except Exception as e:  # noqa: BLE001 - 다시 보내기는 다음 주기에 또 한다
        # 예외 메시지에는 원문이 섞일 수 있어서 종류와 위치만 남긴다
        log.error("%s 실패 (%s)\n%s", what, type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))
        return 1


def _in_background(job):
    threading.Thread(target=job, name="conversation-end", daemon=True).start()


class TurnRouter:
    def __init__(self, *, usage: UsageGate, make_safety, make_todos=None, make_interests=None,
                 run_later=_in_background):
        """make_safety(conversation_id) → SafetyConversation, make_todos(conversation_id) → TodoConversation,
        make_interests(conversation_id) → InterestCollector.

        run_later(job): 앞 대화의 마무리(안전 흐름, 관심사)를 돌릴 곳 (기본은 스레드. 테스트는 바로 돌리거나 모아 둠).
        """
        self.usage = usage
        self.make_safety = make_safety
        self.make_todos = make_todos
        self.make_interests = make_interests
        self.run_later = run_later
        self.safety = None
        self.todos = None
        self.interests = None
        self._open = False  # 지금 대화를 아직 마무리하지 않았는지
        self.conversation: Conversation | None = None  # 지금 대화 (service.py가 기록에 씀)
        self.retired: list = []  # 앞 대화의 안전 흐름 중 B에 아직 못 보낸 것이 있는 것
        self._retired_lock = threading.Lock()
        # 대화를 시작·마무리할 때만 잡는다. 말 처리(handle)와 30초 주기(flush)가 다른 스레드라서,
        # 둘이 동시에 대화를 바꾸지 않게 한다 (LLM·B 호출은 이 잠금 밖, 뒤에서)
        self._boundary_lock = threading.Lock()

    def handle(self, text: str, message_id: str | None = None, seen_card=UNSEEN) -> Turn:
        """seen_card: 앱이 보여 주던 할 일 카드의 card_id (없으면 None, 모르면 UNSEEN). todos/flow.py handle 참고."""
        with self._boundary_lock:
            conv, is_new = self.usage.next_turn()  # 네트워크 없음: 안전 감지가 사용량 확인을 기다리지 않게
            if is_new:
                self._start(conv)

        said = self.safety.handle(text, message_id)
        action, self.safety.action = self.safety.action, None
        warning = self.safety.warning()
        # 할 일 카드는 다른 흐름이 답해도 그대로 기다림 → 답마다 지금 카드를 실어 보냄 (앱이 카드를 계속 보이게)
        card = self.todos.card() if self.todos is not None else None
        # 할 일 흐름이 이 말을 받지 않아도, 앱이 못 받은 앞 카드의 결과는 실어 보냄 (결과 줄이 영영 빠지지 않게)
        missed = self.todos.missed(seen_card) if self.todos is not None and seen_card is not UNSEEN else None
        if said is not None:
            # 사기·응급 경고와 그 대답은 횟수에 세지 않는다 (명세 6 "세지 않는 것")
            self._overheard(text)
            return Turn(said, SAFETY, conv.conversation_id, action, warning, card, missed)

        admission = self.usage.admit(conv)
        if admission in (NO_ACCOUNT, CLOSED):
            self._overheard(text)
        # 오늘 대화를 마무리했으면 할 일 카드도 내린다 (말로는 대답할 수 없는데 버튼만 받으면 안 되므로)
        if admission == NO_ACCOUNT:
            return Turn(usage_speech.unavailable_account(), USAGE, conv.conversation_id, action, warning, None, missed)
        if admission == CLOSED:
            line = usage_speech.closing_again() if conv.closing_said else usage_speech.closing()
            conv.closing_said = True
            return Turn(line, USAGE, conv.conversation_id, action, warning, None, missed)

        if self.interests is not None:
            self.interests.hear(text, message_id)  # 모으기만 함 (네트워크 없음)
        if self.todos is not None:
            if seen_card is UNSEEN:
                said = self.todos.handle(text, message_id)
            else:
                said = self.todos.handle(text, message_id, seen_card=seen_card)
            card = self.todos.card()
            if said is not None:
                return Turn(said, TODOS, conv.conversation_id, action, warning, card, self.todos.closed)
        closed = getattr(self.todos, "closed", None) if self.todos is not None else None
        return Turn(None, None, conv.conversation_id, action, warning, card, closed)

    def answer_todo(self, card_id: str, button: str, message_id: str | None = None) -> Turn | None:
        """할 일 확인 카드(T5)의 버튼. 말로 대답한 것과 같이 할 일 흐름에 넘긴다. 카드가 지났으면 None.

        안전 감지·사용량은 거치지 않는다: 버튼은 새로 한 말이 아니라 카드에 대한 대답이고, 경고를 기다리는 중에
        "네"가 경고의 대답으로 읽히면 안 되기 때문. 말이 없어 대화가 끝났으면(10분) 카드도 지난 것으로 본다.
        버튼도 어르신이 대화를 이어 가는 것이라 마지막으로 말한 때를 지금으로 바꾼다 (안 그러면 버튼으로만 대답하는
        동안 말한 지 10분이 지나 대화가 끝나고, 기다리던 다음 할 일 카드가 사라짐). 지난 카드의 버튼은 대화를 이어 가지
        않는다 (받지 않는 요청이 대화를 끝없이 늘리지 않게)
        """
        with self._boundary_lock:
            todos, safety, conv = self.todos, self.safety, self.conversation
            now = self.usage.clock()
            if todos is None or conv is None or not self._open or self.usage.is_over(conv, now):
                return None
            if not todos.accepts(card_id, button):
                return None
            if conv.admission in (CLOSED, NO_ACCOUNT):
                return None  # 오늘 대화를 마무리함: 말로 한 대답처럼 버튼도 받지 않음 (등록하지 않고, 대화를 늘리지 않음)
            conv.last_at = now
        said = todos.answer(card_id, button, message_id)
        if said is None:
            return None
        warning = safety.warning() if safety is not None else None
        return Turn(said, TODOS, conv.conversation_id, None, warning, todos.card(), todos.closed)

    def choose(self, choice: str) -> tuple[str, Turn | None]:
        """경고 화면(#27)의 버튼. 지금 기다리는 경고에 어르신의 선택을 보낸다 (명세 4-2).

        (결과, Turn). 결과는 safety.flow의 CHOSEN / NO_WARNING / NOT_OFFERED이고 CHOSEN일 때만 Turn이 있다.
        말로 고를 때(handle)와 같은 respond()를 부르므로 B에 보내는 것·action·들려 드릴 말이 같다.
        사용량에 세지 않는다 (경고와 그 대답은 명세 6 "세지 않는 것")
        """
        with self._boundary_lock:
            safety, todos, conv = self.safety, self.todos, self.conversation
        if safety is None or conv is None:
            return NO_WARNING, None
        result, said = safety.choose(choice)
        if result != CHOSEN:
            return result, None
        action, safety.action = safety.action, None
        card = todos.card() if todos is not None else None
        return result, Turn(said, SAFETY, conv.conversation_id, action, safety.warning(), card)

    def _overheard(self, text: str) -> None:
        """할 일 흐름이 받지 않은 말도 '바로 앞 말'로 알려 준다 (할 일 문지기, #94)."""
        if self.todos is not None:
            self.todos.overhear(text)

    def flush(self) -> int:
        """B에 못 보낸 것을 모두 다시 보낸다. 아직 못 보낸 수 (긴급 알림 + 앞 대화 흐름 + 사용량 기록).

        말 처리와 동시에 불러도 된다: 긴급 알림은 알림마다, 사용량 큐는 큐에 잠금이 있다. 그래서 B를 기다리는 동안
        어르신의 말 처리(service.py의 세션 잠금)를 막지 않는다.
        """
        self._end_if_silent()
        current = self.safety  # 말 처리 중에 새 대화로 바뀌어도 앞 흐름은 _retire가 맡는다
        left = _try_flush(current.flush, "긴급 알림 다시 보내기") if current is not None else 0
        with self._retired_lock:
            self.retired = [s for s in self.retired if _try_flush(s.flush, "앞 대화 긴급 알림 다시 보내기") > 0]
            left += len(self.retired)
        return left + _try_flush(self.usage.flush, "사용량 기록 다시 보내기")

    def _end_if_silent(self):
        """말이 없어 대화가 끝났으면 (usage.is_over, 명세 6 "대화 1회") 어르신이 다시 말씀하시기 전이라도 마무리한다.

        새 대화가 시작될 때와 같은 마무리(_end): 대답을 기다리던 경고는 무응답으로 보내고, 관심사를 보낸다.
        다시 말씀하시면 usage.next_turn()이 같은 기준으로 새 대화를 시작하므로, 끝난 대화에 말이 더 붙지 않는다.
        """
        with self._boundary_lock:
            conv = self.conversation
            if self._open and conv is not None and self.usage.is_over(conv, self.usage.clock()):
                self._end()

    def _end(self):
        """지금 대화 마무리 (새 대화가 시작되거나, 말이 없어 끝남). B·LLM 호출이라 뒤에서 (run_later).

        _boundary_lock을 잡고 부른다.
        """
        safety, interests = self.safety, self.interests
        self._open = False
        self.safety = self.interests = None
        if safety is not None:
            self.run_later(lambda: self._retire(safety))
        if interests is not None:
            self.run_later(lambda: _try_flush(interests.finish, "관심사 보내기"))

    def _retire(self, safety):
        """앞 대화의 안전 흐름 마무리: 10분 넘게 대답이 없었으니 무응답으로 보내고, 못 보낸 것을 다시 보낸다."""
        with self._retired_lock:
            # 뒤에서 도는 스레드라 예외가 나면 아무도 모른다 → 잡아서 retired에 남기고 flush()에서 다시
            left = _try_flush(lambda: (safety.expire(), safety.flush())[1], "앞 대화 긴급 알림 마무리")
            if left > 0:
                self.retired.append(safety)  # 버리면 보호자가 끝내 알림을 못 받음
                log.warning("앞 대화의 긴급 알림을 아직 B에 못 보냄, 나중에 다시 보냄")

    def _start(self, conv: Conversation):
        """_boundary_lock을 잡고 부른다."""
        if self._open:
            self._end()  # 앞 대화 마무리는 뒤에서: 새 대화의 안전 감지를 기다리게 하지 않음
        self._open = True
        self.conversation = conv
        self.safety = self.make_safety(conv.conversation_id)
        self.todos = self.make_todos(conv.conversation_id) if self.make_todos else None
        self.interests = self.make_interests(conv.conversation_id) if self.make_interests else None
