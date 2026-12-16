"""어르신 한 분의 대화 세션 (#21). 앱(또는 api_server.py)은 어르신이 말할 때마다 handle()만 부른다.

    TurnRouter (conversation.py): 안전 감지 → 사용량 → 할 일
        └ 아무도 답하지 않으면 → ChatEngine (chat/engine.py)이 말벗으로 답함
    ConversationLog (chat/store.py): 어르신 말과 AI 말을 모두 기록 → 하루 요약 배치(#29)의 입력

build_session()은 실제 Claude와 B(또는 B mock)에 붙인 세션을 만든다. 테스트는 CompanionSession에 가짜를 넣는다.

- 같은 message_id가 다시 오면(앱이 응답을 못 받아 다시 보냄) 처리하지 않고 같은 답을 돌려준다.
  "네"를 두 번 처리하면 어르신이 동의하지 않은 할 일까지 등록되기 때문 (명세 1 "동의한 뒤에만 호출")
- 안전·사용량·할 일 처리(router)가 끝난 뒤 기록이나 말벗에서 예외가 나도 답을 돌려주고 기억한다. 할 일 등록·
  긴급 알림은 이미 했으므로, 예외로 끝내면 앱이 다시 보낼 때 그 일을 또 하게 된다
- flush()는 B에 못 보낸 긴급 알림·선택(명세 4)과 사용량 기록(6-2)을 다시 보낸다 (TurnRouter.flush). 서버가
  주기적으로 부른다 (api_server.py). 어르신이 넘어져서 더 말을 못 하셔도 보호자에게 알림이 가야 하기 때문
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import traceback
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from .chat.engine import ChatEngine, missed
from .chat.store import AI, SENIOR, ConversationLog, DbConversationLog
from .clock import KST
from .conversation import TurnRouter
from .safety.flow import CHOSEN
from .todos.flow import UNSEEN
from .users import UserApi, UserProfile

log = logging.getLogger(__name__)

CHAT = "chat"
# 대화 기록에 남길, 화면 버튼으로 고른 것 (말로 했다면 이렇게 했을 것)
BUTTON_SAID = {
    "guardian_check_requested": "가족에게 확인해 볼게",
    "guardian_call_requested": "보호자에게 전화해 줘",
    "call_119_requested": "119 불러 줘",
    "helpline_109": "109에 연결해 줘",
    "dismissed": "괜찮아",
}
REMEMBER_REPLIES = 20  # 같은 message_id로 다시 오면 같은 답을 돌려주려고 기억해 두는 최근 답 수


@dataclass(frozen=True)
class Reply:
    text: str
    handled_by: str             # safety / usage / todos / chat
    conversation_id: str
    action: str | None = None   # 앱이 걸 전화 (call_119 / call_guardian / call_109)
    warning: dict | None = None  # 대답을 기다리는 사기·응급 경고 (경고 화면 #27). 없으면 None
    todo_card: dict | None = None    # 대답을 기다리는 할 일 확인 카드 (앱 T5). 없으면 None
    todo_result: dict | None = None  # 이번에 끝난 카드와 결과. 없으면 None


class CompanionSession:
    def __init__(self, *, user_id: str, router: TurnRouter, chat: ChatEngine, log: ConversationLog,
                 users: UserApi | None = None, clock=lambda: dt.datetime.now(KST),
                 new_message_id=lambda: f"m_{uuid.uuid4().hex[:12]}", recommender=None, weather=None):
        self.user_id = user_id
        self.recommender = recommender  # 오늘의 추천 (#33). 없으면 추천하지 않음
        self.weather = weather  # 오늘 날씨 (#32, weather/client.py WeatherApi). 없으면 날씨 없이 추천
        self.router = router
        self.chat = chat
        self.log = log
        self.users = users
        self.clock = clock
        self.new_message_id = new_message_id
        self.lock = threading.Lock()  # 한 분의 말은 차례로 처리 (흐름마다 상태가 있음)
        self.answered: OrderedDict[str, Reply] = OrderedDict()  # 앱이 준 message_id → 그때 한 답

    def handle(self, text: str, message_id: str | None = None, seen_card=UNSEEN) -> Reply:
        """seen_card: 앱이 이 말을 들을 때 보여 주던 할 일 카드의 card_id (없으면 None). todos/flow.py handle 참고."""
        with self.lock:  # 다시 보낸 요청이 처리 중에 와도 앞 요청이 끝난 뒤 아래에서 걸러짐
            if message_id is not None and message_id in self.answered:
                return self.answered[message_id]  # 다시 처리하지도, 다시 기록하지도 않음
            reply = self._handle(text, message_id, seen_card)
            if message_id is not None:
                self.answered[message_id] = reply
                if len(self.answered) > REMEMBER_REPLIES:
                    self.answered.popitem(last=False)
            return reply

    def choose(self, choice: str, message_id: str) -> tuple[str, Reply | None]:
        """경고 화면(#27)의 버튼. (결과, 답). 결과는 safety.flow의 CHOSEN / NO_WARNING / NOT_OFFERED.

        CHOSEN이 아니면 답이 없고 기억하지도 않는다 (아무것도 하지 않았으므로).

        말 한 마디와 같은 message_id 규칙: 같은 값으로 다시 오면 처리하지 않고 같은 답 (선택을 두 번 보내지 않게).
        대화 기록에는 어르신이 버튼으로 고른 것을 말처럼 남긴다 (하루 요약이 흐름을 알 수 있게)
        """
        with self.lock:
            if message_id in self.answered:
                return CHOSEN, self.answered[message_id]
            result, turn = self.router.choose(choice)
            if turn is None:
                return result, None
            reply = _reply(turn, turn.reply or "", turn.handled_by)
            conv = self.router.conversation
            try:
                if conv is not None:
                    self.log.record(conversation_id=conv.conversation_id, started_at=conv.started_at,
                                    speaker=SENIOR, text=f"(화면 버튼) {BUTTON_SAID.get(choice, choice)}",
                                    at=self.clock())
                    if reply.text:
                        self.log.record(conversation_id=conv.conversation_id, started_at=conv.started_at,
                                        speaker=AI, text=reply.text, at=self.clock(), handled_by=reply.handled_by)
            except Exception as e:  # noqa: BLE001 - 선택은 이미 B에 보냄. 기록 실패로 다시 보내게 하지 않음
                log.error("대화 기록 실패 (%s)", type(e).__name__)
            self.answered[message_id] = reply
            if len(self.answered) > REMEMBER_REPLIES:
                self.answered.popitem(last=False)
            return CHOSEN, reply

    def _handle(self, text: str, message_id: str | None, seen_card=UNSEEN) -> Reply:
        message_id = message_id or self.new_message_id()
        heard_at = self.clock()
        if seen_card is UNSEEN:
            turn = self.router.handle(text, message_id)
        else:
            turn = self.router.handle(text, message_id, seen_card=seen_card)  # 여기서 예외면 아직 한 일이 없을 수 있어 기억하지 않음
        conv = self.router.conversation
        try:
            return self._answer(text, turn, conv, heard_at)
        except Exception as e:  # noqa: BLE001 - router가 한 일(할 일 등록·알림)을 다시 하지 않게 답을 돌려줌
            log.error("대화 기록·말벗 실패 (%s)\n%s", type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))
            return _reply(turn, turn.reply or missed(), turn.handled_by or CHAT)

    def _answer(self, text: str, turn, conv, heard_at: dt.datetime) -> Reply:
        self.log.record(conversation_id=conv.conversation_id, started_at=conv.started_at, speaker=SENIOR,
                        text=text, at=heard_at)
        if turn.reply is not None:
            reply = _reply(turn, turn.reply, turn.handled_by)
        else:
            answer = self.chat.reply(
                history=self.log.turns(conv.conversation_id),
                profile=self._profile(),
                now=heard_at,
                earlier_today=self.log.earlier_today(conv.conversation_id, heard_at.date()),
            )
            reply = _reply(turn, answer.text, CHAT)
        self.log.record(conversation_id=conv.conversation_id, started_at=conv.started_at, speaker=AI,
                        text=reply.text, at=self.clock(), handled_by=reply.handled_by)
        return reply

    def answer_todo(self, card_id: str, button: str, message_id: str) -> Reply | None:
        """할 일 확인 카드(T5)의 버튼 (todos/flow.py BUTTON_SAID). 카드가 지났으면 None (한 일 없음, 기억하지 않음).

        message_id 규칙은 말 한 마디와 같다 ("네"를 두 번 처리하면 동의하지 않은 다음 할 일까지 등록될 수 있음).
        대화 기록에는 버튼으로 한 대답을 말처럼 남긴다 (경고 버튼과 같이)
        """
        from .todos.flow import BUTTON_SAID as TODO_SAID

        with self.lock:
            if message_id in self.answered:
                return self.answered[message_id]
            heard_at = self.clock()
            turn = self.router.answer_todo(card_id, button, message_id)
            if turn is None:
                return None
            reply = _reply(turn, turn.reply or "", turn.handled_by)
            conv = self.router.conversation
            try:
                if conv is not None:
                    self.log.record(conversation_id=conv.conversation_id, started_at=conv.started_at,
                                    speaker=SENIOR, text=f"(화면 버튼) {TODO_SAID[button]}", at=heard_at)
                    self.log.record(conversation_id=conv.conversation_id, started_at=conv.started_at,
                                    speaker=AI, text=reply.text, at=self.clock(), handled_by=reply.handled_by)
            except Exception as e:  # noqa: BLE001 - 등록은 이미 함. 기록 실패로 다시 보내게 하지 않음
                log.error("대화 기록 실패 (%s)", type(e).__name__)
            self.answered[message_id] = reply
            if len(self.answered) > REMEMBER_REPLIES:
                self.answered.popitem(last=False)
            return reply

    def recommend(self) -> list:
        """오늘의 추천 2~3개 (홈 카드 #34). 말 처리와 상관없어서 세션 잠금을 잡지 않는다."""
        if self.recommender is None:
            return []
        weather = self.weather.today(self._profile().area_name) if self.weather is not None else None
        return self.recommender.recommend(weather=weather)

    def flush(self) -> int:
        """B에 못 보낸 것을 다시 보내고, DB에 못 넣은 대화 기록을 넣는다. 아직 못 한 수.
        세션 잠금을 잡지 않아서 B·DB 장애 때도 말 처리를 막지 않는다."""
        left = self.router.flush()
        flush_log = getattr(self.log, "flush", None)  # DB 기록만 (파일 기록은 그때그때 씀)
        return left + (flush_log() if flush_log is not None else 0)

    def _profile(self) -> UserProfile:
        found = self.users.profile(self.user_id) if self.users is not None else None
        return found or UserProfile(self.user_id)


def _reply(turn, text: str, handled_by: str) -> Reply:
    return Reply(text, handled_by, turn.conversation_id, turn.action, turn.warning, turn.todo_card, turn.todo_result)


@dataclass(frozen=True)
class BUrls:
    """B(또는 B mock) 주소. 기본값은 tools/mocks의 mock 포트."""
    todos: str = "http://127.0.0.1:8045"
    alerts: str = "http://127.0.0.1:8049"
    users: str = "http://127.0.0.1:8042"   # 명세 6 사용량과 7 사용자 정보가 같은 mock
    interests: str = "http://127.0.0.1:8057"  # 명세 2 관심사 (명세 5 모임 목록과 같은 mock)
    meetups: str = "http://127.0.0.1:8057"    # 명세 5 모임 목록


def build_session(user_id: str, *, b: BUrls = BUrls(), log_dir: Path | None = Path(".conversations"),
                  queue_dir: Path | None = Path(".queue"), client=None, db=None, outbox=None,
                  weather=None) -> CompanionSession:
    """실제 Claude와 B에 붙인 세션. ANTHROPIC_API_KEY(또는 ant auth login)가 필요하다.

    client: 여러 어르신의 세션이 Claude client(연결 풀) 하나를 같이 쓰게 넘긴다 (api_server.py).
    queue_dir: 못 보낸 6-2 기록 큐. 어르신마다 파일이 따로라 서로 덮어쓰지 않는다.
    db: 주면(companion/db.py Db) 대화 기록과 6-2 큐를 log_dir·queue_dir 대신 DB에 둔다 (#18).
    outbox: 못 보낸 긴급 알림을 DB에도 남김 (safety/outbox.py AlertOutbox). 서버를 다시 켜도 보내려고.
    weather: 오늘 날씨 (weather/client.py WeatherApi). 하루 한 번 받은 것을 모든 세션이 같이 쓰게 넘긴다. 없으면 날씨 없이 추천.
    """
    from .interests.b_client import InterestApi
    from .interests.extract import ClaudeInterestExtractor
    from .interests.flow import InterestCollector
    from .llm import voice_client
    from .recommend.b_client import MeetupApi
    from .recommend.engine import Recommender
    from .recommend.ideas import ClaudeIdeaMaker
    from .safety.b_client import AlertApi
    from .safety.detect import (
        ClaudeEmergencyClassifier,
        ClaudeFraudClassifier,
        EmergencyDetector,
        FraudDetector,
    )
    from .safety.flow import SafetyConversation
    from .todos.b_client import TodoApi
    from .todos.extract import ClaudeTodoExtractor
    from .todos.flow import TodoConversation
    from .usage.b_client import UsageApi
    from .usage.gate import UsageGate
    from .usage.queue import DbRecordQueue, RecordQueue

    client, api_errors = voice_client(client)  # 감지·추출·대화가 한 client를 같이 씀
    alerts, todos = AlertApi.for_voice(b.alerts), TodoApi.for_voice(b.todos)
    detectors = [EmergencyDetector(ClaudeEmergencyClassifier(client, api_errors=api_errors)),
                 FraudDetector(ClaudeFraudClassifier(client, api_errors=api_errors))]
    extractor = ClaudeTodoExtractor(client, api_errors=api_errors)
    interest_extractor, interest_api = ClaudeInterestExtractor(client, api_errors=api_errors), InterestApi(b.interests)

    if db is not None:
        queue = DbRecordQueue(db, user_id)
        log = DbConversationLog(user_id, db)
    else:
        queue = RecordQueue(queue_dir / f"usage_{user_id}.json" if queue_dir else None)
        log = ConversationLog(user_id, log_dir)

    router = TurnRouter(
        usage=UsageGate(user_id=user_id, api=UsageApi(b.users), queue=queue),
        make_safety=lambda cid: SafetyConversation(user_id=user_id, conversation_id=cid, api=alerts,
                                                   detectors=detectors, outbox=outbox),
        make_todos=lambda cid: TodoConversation(user_id=user_id, conversation_id=cid, extractor=extractor,
                                                api=todos),
        make_interests=lambda cid: InterestCollector(user_id=user_id, conversation_id=cid,
                                                     extractor=interest_extractor, api=interest_api),
    )
    recommender = Recommender(user_id=user_id, log=log, ideas=ClaudeIdeaMaker(client, api_errors=api_errors),
                              meetups=MeetupApi(b.meetups))
    return CompanionSession(user_id=user_id, router=router, chat=ChatEngine(client, api_errors=api_errors),
                            log=log, users=UserApi(b.users), recommender=recommender, weather=weather)
