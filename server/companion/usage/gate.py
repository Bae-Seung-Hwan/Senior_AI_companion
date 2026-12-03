"""대화 경계와 사용량 확인 (#24, 명세 6).

- **대화 1회**: 어르신이 첫 마디를 한 때 시작. 말이 10분 이상 없다가 다시 말하면 새 대화 (명세 6, 명세 2와 같은 기준)
- 새 대화의 첫 마디 중 **안전 감지가 받지 않은 첫 마디**에서 6-1로 확인하고, 허용되면 6-2로 한 번 기록한다.
  사기·응급 경고만 오간 대화와 마무리 인사는 세지 않는다 (명세 6 "세지 않는 것")
- 6-1이 실패하거나 늦으면 허용한다 (명세 6 권장). 이미 시작한 대화는 6-2 결과가 allowed: false여도 끊지 않는다
- 사용자 사용량 확인은 사용자 한 명에 UsageGate 하나 (대화가 바뀌어도 유지)
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from dataclasses import dataclass

from ..clock import KST, parse_aware
from .b_client import LIMITED, RECORDED, REJECTED, UNKNOWN, USER_NOT_FOUND, UsageApi
from .queue import RecordQueue

log = logging.getLogger(__name__)

SILENCE_GAP = dt.timedelta(minutes=10)  # 임시 (명세 6 "대화 1회")

OPEN = "open"            # 대화해도 됨
CLOSED = "closed"        # 오늘 한도를 다 씀 → 마무리
NO_ACCOUNT = "no_account"  # B에 사용자가 없음 → 대화를 시작하지 않음


@dataclass
class Conversation:
    conversation_id: str
    started_at: dt.datetime
    last_at: dt.datetime
    request_id: str               # 이 대화의 6-2 request_id. 재시도·나중 기록에도 같은 값 (명세 6-2)
    counted_from: dt.datetime | None = None  # 6-2 started_at. 보통 started_at, 자정 뒤 다시 열면 그 시각
    admission: str | None = None  # 아직 확인 전이면 None
    reopen_at: dt.datetime | None = None  # CLOSED일 때 횟수가 다시 채워지는 시각 (6-1 resets_at)
    closing_said: bool = False


class UsageGate:
    def __init__(
        self,
        *,
        user_id: str,
        api: UsageApi,
        queue: RecordQueue | None = None,
        clock=lambda: dt.datetime.now(KST),
        new_conversation_id=lambda: f"c_{uuid.uuid4().hex[:12]}",
        new_request_id=lambda: str(uuid.uuid4()),
        silence_gap: dt.timedelta = SILENCE_GAP,
    ):
        self.user_id = user_id
        self.api = api
        self.queue = queue if queue is not None else RecordQueue()
        self.clock = clock
        self.new_conversation_id = new_conversation_id
        self.new_request_id = new_request_id
        self.silence_gap = silence_gap
        self.current: Conversation | None = None

    def next_turn(self) -> tuple[Conversation, bool]:
        """어르신이 말할 때마다 먼저 부른다. (지금 대화, 새 대화인지). 네트워크를 쓰지 않는다."""
        now = self.clock()
        conv = self.current
        if conv is None or self.is_over(conv, now):
            conv = Conversation(conversation_id=self.new_conversation_id(), started_at=now, last_at=now,
                                request_id=self.new_request_id())
            self.current = conv
            return conv, True
        conv.last_at = now
        return conv, False

    def is_over(self, conv: Conversation, now: dt.datetime) -> bool:
        """이 대화가 끝났는지 (말이 silence_gap 이상 없음). 대화 경계는 여기서만 판단한다 (명세 2·6 같은 기준)."""
        return now - conv.last_at >= self.silence_gap

    def admit(self, conv: Conversation) -> str:
        """이 대화를 이어 가도 되는지 (OPEN / CLOSED / NO_ACCOUNT). 대화마다 한 번만 확인하고 기록한다."""
        now = self.clock()
        if conv.admission == CLOSED and conv.reopen_at is not None and now >= conv.reopen_at:
            # 자정이 지나 횟수가 다시 채워짐 → 다시 확인. 허용되면 **새 날의 대화 1회**로 기록한다
            # (B는 started_at으로 날짜를 정하므로 어제 시각을 보내면 어제 몫으로 셈)
            conv.admission, conv.closing_said = None, False
            conv.request_id, conv.counted_from = self.new_request_id(), now
        if conv.admission is not None:
            return conv.admission
        check = self.api.today(self.user_id)
        if check.status == USER_NOT_FOUND:
            log.error("대화 사용량: 사용자 없음 (%s)", self.user_id)
            conv.admission = NO_ACCOUNT
        elif check.status == LIMITED:
            conv.admission = CLOSED
            conv.reopen_at = parse_aware(check.resets_at) or _next_midnight(self.clock())
        else:
            if check.status == UNKNOWN:
                log.warning("대화 사용량 확인 실패, 대화를 허용함")  # 명세 6 권장: 어르신이 기다리므로 허용
            conv.admission = OPEN
            if self._record(conv) == USER_NOT_FOUND:
                conv.admission = NO_ACCOUNT  # 6-1은 몰랐지만 6-2에서 사용자 없음 → 대화를 시작하지 않음
        return conv.admission

    def _record(self, conv: Conversation) -> str:
        body = {
            "request_id": conv.request_id,
            "user_id": self.user_id,
            "conversation_id": conv.conversation_id,
            # B는 이 시각으로 날짜를 정하므로 나중에 늦게 기록해도 맞는 날에 들어간다 (명세 6-2)
            "started_at": (conv.counted_from or conv.started_at).isoformat(timespec="seconds"),
        }
        result = self.api.record(body, quick=True)
        if result.status == USER_NOT_FOUND:
            log.error("대화 기록: 사용자 없음 (%s)", self.user_id)
        elif result.status == REJECTED:
            # 형식 거절은 다시 보내도 같다 (A 요청 버그일 가능성). 큐에 넣지 않는다
            log.warning("대화 기록 거절 (%s), 다시 보내지 않음", result.error_code)
        elif result.status != RECORDED:
            # 이미 시작한 대화는 끊지 않는다. 나중에 같은 request_id로 (queue.flush)
            log.warning("대화 기록 실패 (%s), 큐에 넣고 나중에 다시 보냄", result.status)
            self.queue.add(body)
        return result.status

    def flush(self) -> int:
        """큐에 남은 기록을 다시 보낸다 (백그라운드 작업에서 부름). 남은 개수."""
        return self.queue.flush(self.api)


def _next_midnight(now: dt.datetime) -> dt.datetime:
    """resets_at을 못 읽었을 때: 사용자 시간대(지금은 KST)의 다음 자정."""
    local = now.astimezone(KST)
    return dt.datetime.combine(local.date() + dt.timedelta(days=1), dt.time(0), tzinfo=KST)

