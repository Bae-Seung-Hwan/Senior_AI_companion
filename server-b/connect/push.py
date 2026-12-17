"""할 일, 하루 요약, 긴급 알림이 공유하는 발송 인터페이스."""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

log = logging.getLogger("connect.notifier")


@dataclass(frozen=True)
class Push:
    user_id: int
    tokens: tuple[str, ...]
    title: str
    body: str
    data: dict = field(default_factory=dict)  # 앱이 T6을 열 때 쓰는 값 (reminder_id, todo_id, occurrence_date, …)
    urgent: bool = False


@dataclass(frozen=True)
class ExpoAttempt:
    started_at: datetime
    tickets: tuple[tuple[str, str], ...]  # (Expo ticket ID, push token)
    invalid_tokens: tuple[str, ...]


@dataclass(frozen=True)
class SendResult:
    ok: bool
    error_code: str | None = None
    provider_message_id: str | None = None
    expo: ExpoAttempt | None = None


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
