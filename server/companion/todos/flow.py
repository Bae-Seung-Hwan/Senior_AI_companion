"""말로 할 일 등록 흐름 (#22).

대화 하나에 TodoConversation 하나를 만든다. 어르신이 말할 때마다 handle()을 부르면:

1. 할 일 확인 중이 아니면 발화에서 할 일을 뽑는다 (extract.py)
2. 시각을 모르면 "몇 시로 알려 드릴까요?"라고 한 번 묻는다 (명세 1)
3. "내일 오후 3시 반 치과 예약, 등록해 드릴까요?"라고 확인한다
4. **"네"라고 했을 때만** B에 등록하고 결과를 말한다 (명세 1: 동의한 뒤에만 호출)

handle()이 None을 돌려주면 할 일과 상관없는 말이므로 일반 대화가 답하면 된다.

**확인 카드 (앱 T5, docs/screens/senior-todos.md)**: 소리로 묻는 것과 같은 내용을 대화 화면에 카드로 띄운다.
- card(): 지금 대답을 기다리는 카드 (시각을 묻는 중 / 등록할지 묻는 중). 내용이 바뀌면 새 card_id
- closed: 이번 마디에서 끝난 카드와 그 결과 (등록함·이미 있음·거절·등록하지 않음·실패). 다음 마디에서 지움
- answer(): 카드 버튼. **말로 대답한 것과 똑같이** handle()에 넘긴다. 지금 카드의 card_id가 아니면 아무것도 하지
  않는다 (앞 카드를 보고 누른 "네"가 늦게 와서 다음 할 일에 동의한 것이 되지 않게)
- handle(seen_card=…): 말도 앱이 보고 있던 카드를 함께 받는다. 지금 카드가 아니면 대답으로 읽지 않고 지금 카드를
  다시 여쭌다 (버튼 응답을 못 받아 앱에 앞 카드가 남은 채 "네"라고 하시면, 그 "네"가 다음 할 일 등록이 되지 않게)
  앱이 보고 있던 카드가 마지막으로 끝난 카드면 그 결과(closed)도 다시 실어 보낸다 (앱이 결과 줄을 그리게)
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from collections import deque
from dataclasses import replace

from ..clock import KST
from . import speech
from .b_client import CREATED, DUPLICATE, REJECTED, REPLAYED, USER_NOT_FOUND, TodoApi
from .extract import ExtractionError
from .models import TodoDraft
from .parse import (
    NO,
    UNKNOWN_TIME,
    YES,
    drops_time_only,
    instead_hint,
    instead_part,
    only_time_rejected,
    parse_time_answer,
    parse_yes_no,
    refuses,
    says_am_pm,
    says_more,
    time_mentions,
)

log = logging.getLogger(__name__)

ASK_TIME = "ask_time"
CONFIRM = "confirm"

# 카드 버튼 → 말로 했다면 이렇게 했을 말 (parse.py가 알아듣는 말)
BUTTON_SAID = {
    "yes": "네", "no": "아니요",
    "morning": "아침", "noon": "점심", "evening": "저녁", "bedtime": "주무시기 전", "unknown": "몰라요",
}
STAGE_BUTTONS = {CONFIRM: ("yes", "no"), ASK_TIME: ("morning", "noon", "evening", "bedtime", "unknown")}

# 카드 결과 (closed["result"])
REGISTERED = "registered"
ALREADY = "already"            # 409 DUPLICATE_TODO → existing_todo_id
DECLINED = "declined"
NOT_REGISTERED = "not_registered"  # 두 번 알아듣지 못해 접음
FAILED = "failed"              # B가 거절하거나 장애. 앱은 카드를 닫음

# handle(seen_card=)의 기본값: 앱이 보고 있는 카드를 알려 주지 않음 (확인하지 않음)
UNSEEN = object()


class TodoConversation:
    def __init__(
        self,
        *,
        user_id: str,
        conversation_id: str,
        extractor,
        api: TodoApi,
        clock=lambda: dt.datetime.now(KST),
        new_request_id=lambda: str(uuid.uuid4()),
        new_card_id=lambda: f"tc_{uuid.uuid4().hex[:12]}",
    ):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.extractor = extractor
        self.api = api
        self.clock = clock
        self.new_request_id = new_request_id
        self.new_card_id = new_card_id
        self.card_id: str | None = None
        self._card_shape: tuple | None = None  # (단계, 할 일). 바뀌면 새 card_id
        self.closed: dict | None = None  # 이번 마디에서 끝난 카드 (card_id, result, …)
        self.last_closed: dict | None = None  # 마지막으로 끝난 카드 (앱이 그 결과를 못 받았을 때 다시 보냄)

        self.queue: deque[TodoDraft] = deque()
        self.current: TodoDraft | None = None
        self.current_origin_key: tuple | None = None  # 시각을 묻기 전, 처음 뽑았을 때의 key
        self.stage: str | None = None
        self.unclear_count = 0
        # 끝난 할 일(등록함, 이미 있음, 어르신이 거절함). 같은 대화에서 다시 제안하지 않는다.
        # 등록에 실패한 것은 넣지 않는다 → "다시 말씀해 주세요" 뒤에 다시 말하면 다시 제안
        self.settled: set[tuple] = set()
        self.recent: deque[str] = deque(maxlen=4)

    @property
    def today(self) -> dt.date:
        return self.clock().date()

    def handle(self, text: str, message_id: str | None = None, seen_card=UNSEEN) -> str | None:
        """seen_card: 앱이 이 말을 들을 때 보여 주던 카드의 card_id (없으면 None). 주지 않으면(UNSEEN) 확인하지 않는다."""
        missed = self.missed(seen_card)
        self.closed = None
        if seen_card is not UNSEEN and self.stage is not None and seen_card != self.card_id:
            # 어르신은 지금 카드를 못 보셨다 (앞 카드가 남았거나 카드가 없음) → 대답으로 읽지 않고 지금 카드를 다시 여쭘.
            # 같은 말에 새 할 일이 있으면("모레 은행도 가야 해") 뒤에 줄 세움 (버리지 않게)
            self._collect(text, message_id, skip=self.current)
            self.recent.append(text)
            self.closed = missed
            return self._question()
        try:
            if self.stage == CONFIRM:
                return self._on_confirm_answer(text, message_id)
            if self.stage == ASK_TIME:
                return self._on_time_answer(text, message_id)
            return self._on_utterance(text, message_id)
        finally:
            self.recent.append(text)
            self._refresh_card()
            if self.closed is None:
                self.closed = missed

    def missed(self, seen_card=UNSEEN) -> dict | None:
        """앱이 아직 마지막으로 끝난 카드를 보여 주고 있으면 그 결과 (응답을 못 받음 → 다음 답에 다시 실어 결과 줄을 그리게)."""
        if seen_card is UNSEEN or self.last_closed is None or seen_card != self.last_closed["card_id"]:
            return None
        return self.last_closed

    def accepts(self, card_id: str, button: str) -> bool:
        """지금 카드의 그 단계 버튼인지 (answer()가 처리할지)."""
        return self.stage is not None and card_id == self.card_id and button in STAGE_BUTTONS[self.stage]

    def answer(self, card_id: str, button: str, message_id: str | None = None) -> str | None:
        """카드 버튼. 말로 대답한 것과 같이 처리한다. 지금 카드가 아니거나 그 단계의 버튼이 아니면 None (한 일 없음)."""
        if not self.accepts(card_id, button):
            return None
        return self.handle(BUTTON_SAID[button], message_id)

    def _question(self) -> str:
        """지금 카드의 질문 (소리로 다시 여쭐 때)."""
        if self.stage == ASK_TIME:
            return speech.ask_time_question(self.current)
        return speech.confirm_question(self.current, self.today)

    def card(self) -> dict | None:
        """지금 대답을 기다리는 카드. 글은 소리로 한 말과 같은 내용 (날짜는 A가 읽은 그대로 + 실제 날짜)."""
        if self.stage is None:
            return None
        d = self.current
        dated = d.date is not None and d.repeat is None
        if d.time is not None:
            when = speech.time_phrase(d.time)
        else:
            when = speech.hint_phrase(d.time_hint) if d.time_hint is not None else None
        return {
            "card_id": self.card_id,
            "stage": self.stage,
            "title": d.title,
            "date": d.date.isoformat() if dated else None,
            "date_phrase": speech.date_phrase(d.date, self.today) if dated else None,
            "time_phrase": when,
            "repeat_phrase": speech.repeat_phrase(d) or None,
            "more": bool(self.queue),
        }

    def _refresh_card(self):
        shape = (self.stage, self.current) if self.stage is not None else None
        if shape != self._card_shape:
            self._card_shape = shape
            self.card_id = self.new_card_id() if shape is not None else None

    def _close(self, result: str, **extra):
        self.closed = self.last_closed = {"card_id": self.card_id, "result": result, **extra}

    def overhear(self, text: str) -> None:
        """다른 흐름(사기·응급 감지, 사용량)이 답한 말도 바로 앞 말로 기억한다 (#94).

        빼먹으면 문지기가 몇 마디 전의 때("다음 주에")를 바로 앞 말로 보고 상관없는 말에서 Claude를 부른다.
        """
        self.recent.append(text)

    # --- 단계별 처리 ---

    def _on_utterance(self, text: str, message_id: str | None) -> str | None:
        self._collect(text, message_id)
        return self._next()

    def _on_time_answer(self, text: str, message_id: str | None) -> str:
        answer = parse_time_answer(text)
        draft = self.current
        if isinstance(answer, dt.time):
            draft = replace(draft, time=answer, time_hint=None)
        elif answer not in (None, UNKNOWN_TIME):
            draft = replace(draft, time_hint=answer)
        # 몰라요·못 알아들음 → 한 번만 물었으니 시각 없이 확인으로 넘어감 (B는 알림 없이 저장)
        self.current = draft
        self.stage = CONFIRM
        # "세 시요, 그리고 모레 은행도" → 함께 말한 할 일은 뒤에 줄 세움 (같은 할 일을 다시 뽑은 것은 빼고)
        self._collect(text, message_id, skip=draft)
        return speech.confirm_question(draft, self.today)

    def _on_confirm_answer(self, text: str, message_id: str | None) -> str | None:
        answer = parse_yes_no(text)
        collected = False
        if not refuses(text) and self.current.time is not None and drops_time_only(text, self.current.time):
            # "아니 일곱 시 말고" → 그 시각은 아니라는 것만 말함. 오전·오후를 짐작해 뒤집지 않고 몇 시인지 다시 묻는다
            self.current = replace(self.current, time=None, time_hint=None)
            self.stage = ASK_TIME
            self.unclear_count = 0
            if says_more(text, speech.describe(self.current, self.today)):
                self._collect(text, message_id, skip=self.current)
            return speech.ask_time_question(self.current)
        fixed = None if refuses(text) else self._corrected(text, answer)
        if fixed is not None:
            # "아니, 아침 여섯 시" → 시각만 바로잡은 것. 같은 말의 다른 할 일은 뒤에 줄 세우고 고친 모양으로 다시 확인.
            # 다만 그 시각이 같은 말의 다른 할 일 것이면("네, 그리고 열한 시에 안과도") 바로잡기가 아니다
            collected = True
            added = self._collect(text, message_id, skip=fixed, renamed=answer != YES)
            if fixed == self.current and not any(_same_clock(d, fixed) for d in added):
                # "아니, 세 시"(오후 3시 할 일)처럼 바꿀 모양을 정하지 못함. 한 번은 다시 여쭙고,
                # 또 그러시면 거절로 본다 (STT가 "세 시엔 안 돼요"의 뒤를 놓쳤을 수 있음). 끝없이 묻지 않는다
                if answer != NO or self.unclear_count == 0:
                    return self._not_understood()
            elif not any(_same_clock(d, fixed) for d in added):
                self.current = fixed
                self.unclear_count = 0
                return speech.confirm_question(fixed, self.today)
        if answer in (YES, NO) and not collected and says_more(text, speech.describe(self.current, self.today)):
            # "네, 그리고 모레 은행도 가야 해" → 함께 말한 할 일은 뒤에 줄 세움 (지금 할 일을 다시 뽑은 것은 빼고)
            self._collect(text, message_id, skip=self.current)
        if answer == YES:
            reply = self._register(self.current)
            nxt = self._next()
            return f"{reply} {nxt}" if nxt else reply
        if answer == NO:
            self._close(DECLINED)
            self._settle()
            nxt = self._next()
            return f"{speech.declined()} {nxt}" if nxt else speech.declined()
        # 네/아니요가 아님 ("네?"처럼 되물은 것 포함). 그 말에 새 할 일이 있을 수 있으니 뽑아서 뒤에 줄 세운다
        if not collected:
            self._collect(text, message_id)
        return self._not_understood()

    def _not_understood(self) -> str:
        if self.unclear_count == 0:
            self.unclear_count = 1
            return speech.ask_again(self.current, self.today)
        # 두 번 알아듣지 못하면 이 할 일은 등록하지 않고 접는다 (끝난 것으로 치지 않음). 등록된 줄 아시지 않게 알림
        self._close(NOT_REGISTERED)
        gave_up = speech.not_registered(self.current)
        nxt = self._next()
        return f"{gave_up} {nxt}" if nxt else gave_up

    # --- 도우미 ---

    def _corrected(self, text: str, answer: str | None) -> TodoDraft | None:
        """확인 질문에 시각을 바로잡아 대답했으면 고친 할 일을, 아니면 None.

        1~6시를 오후로 읽는 규칙은 여기서 바로잡을 수 있어야 안전하다 ("아니, 아침 여섯 시").
        "네, 저녁 혈압약 맞아요"처럼 제목에 든 때 낱말을 정정으로 보지 않으려고, 동의했으면 정확한 시각만 본다.
        """
        if only_time_rejected(text):
            # "네 시 말고 저녁에" → 대략의 때로 바꿈. "열 시 말고 내일 은행" → 빼 달라는 시각이지 바꾸려는 시각이 아님
            hint = instead_hint(text)
            if hint is not None and (self.current.time is not None or hint != self.current.time_hint):
                return replace(self.current, time=None, time_hint=hint)
            return None
        text = instead_part(text)  # "세 시 말고 네 시" → 바꾸려는 시각은 "말고" 뒤
        parsed = parse_time_answer(text)
        draft = self.current
        if isinstance(parsed, dt.time):
            if draft.time is not None and not says_am_pm(text):
                if answer == NO and _same_clock_time(parsed, draft.time) and time_mentions(text) == 1:
                    # "아니, 일곱 시"(오후 7시 할 일) → 같은 숫자의 다른 쪽(오전 7시). 그런 시각이 드문 쪽이면
                    # ("아니, 세 시"를 새벽 3시로) 바꾸지 않고 그대로 다시 여쭌다. 거절로 접지 않는다
                    other = _other_half(draft.time)
                    return replace(draft, time=other, time_hint=None) if _DAYTIME[0] <= other.hour <= _DAYTIME[1] else draft
                # "네, 일곱 시요"(오후 7시 할 일)처럼 오전·오후 없이 말하면 원래 시각에 가까운 쪽으로 읽는다.
                # 그대로 읽으면 7~12시는 오전이 되어 복약 시각이 12시간 틀어진다. 같은 시각이 되면 정정이 아니다
                parsed = _keep_half_day(parsed, draft.time)
            if parsed == draft.time:
                return None
            return replace(draft, time=parsed, time_hint=None)
        changed_hint = draft.time is not None or parsed != draft.time_hint
        if parsed not in (None, UNKNOWN_TIME) and answer != YES and changed_hint:
            return replace(draft, time=None, time_hint=parsed)
        return None

    def _collect(self, text: str, message_id: str | None, skip: TodoDraft | None = None,
                 renamed: bool = False) -> list[TodoDraft]:
        """발화에서 할 일을 뽑아 대기열에 넣고, 넣은 것을 돌려준다. 끝났거나 이미 기다리는 것은 뺀다.

        skip: 바로잡은 할 일. 추출기가 같은 할 일을 다시 뽑을 수 있어서, 같은 할 일로 보이는 것은 넣지 않는다.
        renamed: 제목이 달라도 종류·날짜·반복·고친 시각이 같으면 같은 할 일로 본다 (_same_todo).
        """
        try:
            drafts = self.extractor.extract(text, self.today, message_id=message_id, recent=tuple(self.recent))
        except ExtractionError:
            return []  # 할 일 제안만 건너뛰고 대화는 계속
        waiting = {d.key for d in self.queue} | {self.current_origin_key}
        if self.current is not None:
            waiting.add(self.current.key)
        added = []
        for draft in drafts:
            if skip is not None and _same_todo(draft, skip, renamed=renamed):
                continue
            if draft.key not in self.settled and draft.key not in waiting:
                waiting.add(draft.key)
                self.queue.append(draft)
                added.append(draft)
        return added

    def _settle(self):
        """지금 할 일을 끝난 것으로 기록 (처음 뽑은 모양과 시각을 채운 모양 둘 다)."""
        self.settled.add(self.current.key)
        self.settled.add(self.current_origin_key)

    def _next(self) -> str | None:
        """대기 중인 다음 할 일을 꺼내 질문한다."""
        self._clear()
        if not self.queue:
            return None
        self.current = self.queue.popleft()
        self.current_origin_key = self.current.key
        if self.current.needs_time:
            self.stage = ASK_TIME
            return speech.ask_time_question(self.current)
        self.stage = CONFIRM
        return speech.confirm_question(self.current, self.today)

    def _clear(self):
        self.current = None
        self.current_origin_key = None
        self.stage = None
        self.unclear_count = 0

    def _register(self, draft: TodoDraft) -> str:
        body = draft.to_request(
            request_id=self.new_request_id(), user_id=self.user_id, conversation_id=self.conversation_id
        )
        result = self.api.register(body)
        if result.status in (CREATED, REPLAYED):
            self._settle()
            self._close(REGISTERED, todo_id=result.todo.get("todo_id"), next_at=result.todo.get("next_at"),
                        reminder=result.todo.get("reminder") is True)
            return speech.registered(draft, self.today, result.todo.get("next_at"), result.todo.get("reminder") is True)
        if result.status == DUPLICATE:
            self._settle()
            self._close(ALREADY, existing_todo_id=result.existing_todo_id)
            return speech.already_registered(draft)
        self._close(FAILED)
        if result.status == REJECTED:  # 로그는 b_client가 남김 (A 요청 버그일 가능성이 커서 warning)
            return speech.invalid_date() if result.error_code == "INVALID_DATE" else speech.try_again()
        if result.status == USER_NOT_FOUND:
            log.error("할 일 등록: 사용자 없음 (%s)", self.user_id)
        return speech.unavailable()


def _same_todo(draft: TodoDraft, fixed: TodoDraft, *, renamed: bool) -> bool:
    """바로잡는 말에서 뽑은 draft가 바로잡은 할 일(fixed)과 같은 것인지.

    제목이 조금 달라도("혈압약" / "혈압약 먹기") 같은 것으로 본다. 제목이 아주 다르면 renamed일 때만("아니, 아침 여섯 시"를
    추출기가 "약국"으로 뽑음) 종류·날짜·반복에 **고친 시각까지** 같아야 같은 것으로 본다. 같은 날의 다른 약속
    ("아니 네 시야, 그리고 열한 시에 안과도")이 소리 없이 빠지지 않게.
    """
    if draft.title == fixed.title or draft.title in fixed.title or fixed.title in draft.title:
        return True
    return (renamed and (draft.kind, draft.date, draft.repeat) == (fixed.kind, fixed.date, fixed.repeat)
            and _same_clock(draft, fixed))


def _same_clock(a: TodoDraft, b: TodoDraft) -> bool:
    """같은 때를 말한 것인지. 시각은 시곗바늘로 비교한다: 바로잡은 시각은 _keep_half_day로 오전·오후가 바뀌었을 수
    있어서 ("오후 10시 반" 할 일에 "열한 시" → 23시), 추출기가 뽑은 다른 할 일의 11시와도 같은 것으로 본다."""
    if a.time is not None and b.time is not None:
        return _same_clock_time(a.time, b.time)
    return (a.time, a.time_hint) == (b.time, b.time_hint)


def _same_clock_time(a: dt.time, b: dt.time) -> bool:
    return (a.hour % 12, a.minute) == (b.hour % 12, b.minute)


def _other_half(t: dt.time) -> dt.time:
    return dt.time((t.hour + 12) % 24, t.minute)


_NEAR = 60  # 분
_DAYTIME = (6, 21)  # "아니, 일곱 시"를 반대쪽으로 바꿀 때 그쪽 시각이 이 안이면 바꾼다 (시)


def _keep_half_day(parsed: dt.time, before: dt.time) -> dt.time:
    """오전·오후 없이 다른 시각으로 고쳤을 때, 원래 시각과 1시간 안쪽이면 원래 쪽(오전·오후)으로.

    "오후 7시 혈압약"에 "아니 일곱 시 반" → 오후 7시 반 (오전 7시 반으로 읽으면 습관처럼 "네" 할 때 12시간 틀어짐).
    "오후 3시 치과"에 "아홉 시"처럼 멀면 parse_time_answer의 규칙대로 둔다.
    """
    other = _other_half(parsed)
    return other if _gap(other, before) <= _NEAR < _gap(parsed, before) else parsed


def _gap(a: dt.time, b: dt.time) -> int:
    diff = abs((a.hour * 60 + a.minute) - (b.hour * 60 + b.minute))
    return min(diff, 24 * 60 - diff)
