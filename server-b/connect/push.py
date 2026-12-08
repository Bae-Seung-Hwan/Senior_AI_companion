"""푸시 한 건과 보내는 쪽 (할 일 알림 #47, 긴급 알림 #49가 같이 씀).

실제로 폰에 보내는 Sender는 아직 없음 (Expo 계정·기기 푸시 토큰이 생기면 Expo 푸시 API로, #50).
지금은 로그만 남기는 LogSender. 로그에는 제목·본문(약 이름, 사기·응급 내용)을 남기지 않음.
"""

import logging
from dataclasses import dataclass, field
from typing import Protocol

log = logging.getLogger("connect.notifier")


@dataclass(frozen=True)
class Push:
    user_id: int
    tokens: tuple[str, ...]
    title: str
    body: str
    data: dict = field(default_factory=dict)  # 앱이 T6을 열 때 쓰는 값 (reminder_id, todo_id, occurrence_date, …)


@dataclass(frozen=True)
class SendResult:
    ok: bool
    error_code: str | None = None
    provider_message_id: str | None = None


class Sender(Protocol):
    needs_tokens: bool

    def send(self, push: Push) -> SendResult: ...


class LogSender:
    """보내지 않고 로그만 (로컬·시연 준비). 제목·본문은 남기지 않음."""

    needs_tokens = False

    def send(self, push: Push) -> SendResult:
        if push.data.get("type") == "guardian_alert":
            log.info("긴급 알림 (로그만): user=u_%s alert=%s kind=%s tokens=%d", push.user_id,
                     push.data.get("alert_id"), push.data.get("kind"), len(push.tokens))
        else:
            log.info("할 일 알림 (로그만): user=u_%s reminder=%s kind=%s tokens=%d", push.user_id,
                     push.data.get("reminder_id"), push.data.get("reminder_kind"), len(push.tokens))
        return SendResult(ok=True)
