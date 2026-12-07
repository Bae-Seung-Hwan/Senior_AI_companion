"""B에 아직 다 보내지 못한 긴급 알림(명세 4-1)·어르신 선택(4-2)을 DB에 남긴다 (#18, companion/db.py).

SafetyConversation은 못 보낸 것을 메모리에 들고 30초마다 다시 보낸다(flow.py flush). 그런데 그 사이 서버가 다시
켜지면(배포·재시작) 메모리가 사라져서, 어르신이 넘어지셨는데 보호자에게 알림이 끝내 가지 않을 수 있었다
(docs/tech-stack.md 2장). 그래서:

- **못 보낸 것이 남아 있는 동안만** `companion.alert_outbox`에 한 줄을 둔다. 다 보내면 지운다.
  B가 바로 받으면(보통) 한 줄도 쓰지 않는다
- 줄마다 owner(서버를 켤 때마다 새 값)를 적는다. 새 서버는 켤 때 **다른 owner의 줄**을 넘겨받아(adopt)
  RecoveredAlerts가 같은 request_id로 다시 보낸다. B는 같은 request_id를 새로 만들지 않으므로(명세 공통 규칙),
  배포 중 잠깐 두 서버가 함께 보내도 알림은 하나다
- 켤 때만 넘겨받으면, 배포 중 새 서버가 켜진 **뒤에** 옛 서버가 남기고 꺼진 줄은 다음 배포까지 아무도 안 보낸다.
  그래서 30초 주기마다 **다른 owner의 줄 중 STALE_AFTER 동안 손대지 않은 줄**도 넘겨받는다. 살아 있는 서버는 못 보낸
  알림을 30초마다 다시 보내며 줄을 고쳐 쓰므로(updated_at), 오래 그대로인 줄은 주인이 꺼진 것이다
- DB에 쓰지 못해도 메모리에서 다시 보내기는 그대로 한다 (DB가 대화를 막지 않게)
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import uuid
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from ..clock import KST
from ..db import clean_json
from .b_client import ACCEPTED, ALREADY_RESPONDED, PERMANENT_FAILURES, AlertApi

log = logging.getLogger(__name__)

MAX_AGE = dt.timedelta(hours=24)  # 이보다 오래 못 보낸 알림은 버림 (사용량 기록 큐와 같은 임시값)
# 다른 서버의 줄이 이만큼 그대로면 그 서버가 꺼졌다고 보고 넘겨받음. 살아 있는 서버는 30초마다 고쳐 씀
STALE_AFTER = dt.timedelta(minutes=2)


@dataclass
class PendingAlert:
    """못 다 보낸 알림 하나 (DB 한 줄)."""

    request_id: str          # 4-1 request_id
    user_id: str
    post_body: dict
    alert_id: str | None = None
    post_gave_up: bool = False
    response_body: dict | None = None
    response_sent: bool = False
    created_at: dt.datetime | None = None

    @property
    def done(self) -> bool:  # flow._Alert.done과 같은 기준
        if self.post_gave_up:
            return True
        return self.alert_id is not None and (self.response_body is None or self.response_sent)


class AlertOutbox:
    def __init__(self, db, *, owner: str | None = None):
        self.db = db
        self.owner = owner or uuid.uuid4().hex

    def keep(self, alert: PendingAlert) -> bool:
        """아직 못 보낸 것이 있는 알림을 남기거나 고친다. DB에 쓰지 못하면 False."""
        try:
            with self.db.connection() as conn:
                conn.execute(
                    """
                    INSERT INTO companion.alert_outbox
                        (request_id, user_id, owner, post_body, alert_id, post_gave_up, response_body, response_sent)
                    VALUES (%(request_id)s, %(user_id)s, %(owner)s, %(post_body)s, %(alert_id)s, %(post_gave_up)s,
                            %(response_body)s, %(response_sent)s)
                    ON CONFLICT (request_id) DO UPDATE
                       SET owner = EXCLUDED.owner, alert_id = EXCLUDED.alert_id,
                           post_gave_up = EXCLUDED.post_gave_up, response_body = EXCLUDED.response_body,
                           response_sent = EXCLUDED.response_sent, updated_at = now()
                    """,
                    {
                        "request_id": alert.request_id, "user_id": alert.user_id, "owner": self.owner,
                        "post_body": Jsonb(clean_json(alert.post_body)), "alert_id": alert.alert_id,
                        "post_gave_up": alert.post_gave_up,
                        "response_body": Jsonb(clean_json(alert.response_body)) if alert.response_body else None,
                        "response_sent": alert.response_sent,
                    },
                )
            return True
        except Exception as e:  # noqa: BLE001 - 메모리에서 다시 보내기는 그대로 함
            log.warning("못 보낸 긴급 알림을 DB에 남기지 못함: %s", type(e).__name__)
            return False

    def forget(self, request_id: str) -> None:
        """다 보낸 알림의 줄을 지운다."""
        try:
            with self.db.connection() as conn:
                conn.execute("DELETE FROM companion.alert_outbox WHERE request_id = %s", (request_id,))
        except Exception as e:  # noqa: BLE001 - 남아 있으면 다음 서버가 한 번 더 보냄 (같은 request_id라 괜찮음)
            log.warning("보낸 긴급 알림을 DB에서 지우지 못함: %s", type(e).__name__)

    def adopt(self, stale_after: dt.timedelta | None = None) -> list[PendingAlert]:
        """꺼진 서버(다른 owner)가 남긴 알림을 넘겨받는다.

        stale_after가 없으면 다른 owner의 줄을 모두 (서버를 켤 때), 있으면 그동안 손대지 않은 줄만 (30초 주기).
        """
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                UPDATE companion.alert_outbox SET owner = %s, updated_at = now()
                 WHERE owner <> %s AND (%s::interval IS NULL OR updated_at < now() - %s::interval)
                RETURNING request_id, user_id, post_body, alert_id, post_gave_up, response_body, response_sent,
                          created_at
                """,
                (self.owner, self.owner, stale_after, stale_after),
            ).fetchall()
        # 먼저 생긴 알림부터 (UPDATE ... RETURNING은 순서를 정하지 않음)
        return sorted((PendingAlert(**r) for r in rows), key=lambda a: (a.created_at, a.request_id))


class RecoveredAlerts:
    """꺼진 서버가 못 보내고 남긴 알림을 다시 보낸다. 서버의 30초 주기(api_server.py flush_forever)가 부른다.

    flow.py의 _post·_patch와 같은 규칙: 4-1이 먼저 가야 4-2를 보내고, 다시 보내도 같은 4xx면 그만둔다.
    """

    def __init__(self, outbox: AlertOutbox, api: AlertApi, *, clock=lambda: dt.datetime.now(KST)):
        self.outbox = outbox
        self.api = api
        self.clock = clock
        self.lock = threading.Lock()
        self.alerts: list[PendingAlert] = []

    def adopt(self, stale_after: dt.timedelta | None = None) -> int:
        """넘겨받은 알림 수. DB를 읽지 못하면 0 (다음 차례에 다시 넘겨받음)."""
        try:
            found = self.outbox.adopt(stale_after)
        except Exception as e:  # noqa: BLE001
            log.error("꺼진 서버가 남긴 긴급 알림을 읽지 못함: %s", type(e).__name__)
            return 0
        with self.lock:
            self.alerts.extend(found)
        if found:
            log.warning("꺼진 서버가 못 보낸 긴급 알림 %d개를 넘겨받아 다시 보냄", len(found))
        return len(found)

    def flush(self) -> int:
        """배포 중 늦게 꺼진 서버가 남긴 줄도 넘겨받고(STALE_AFTER), 다시 보낸다. 아직 못 보낸 수."""
        self.adopt(STALE_AFTER)
        with self.lock:
            alerts = list(self.alerts)
        keep = []
        now = self.clock()
        for alert in alerts:
            if alert.created_at is not None and now - alert.created_at > MAX_AGE:
                log.warning("긴급 알림을 24시간 동안 못 보내서 버림")
                self.outbox.forget(alert.request_id)
                continue
            self._send(alert)
            if alert.done:
                self.outbox.forget(alert.request_id)
            else:
                self.outbox.keep(alert)
                keep.append(alert)
        with self.lock:
            sent = {id(a) for a in alerts} - {id(a) for a in keep}
            self.alerts = [a for a in self.alerts if id(a) not in sent]
            return len(self.alerts)

    def _send(self, alert: PendingAlert) -> None:
        if alert.alert_id is None and not alert.post_gave_up:
            result = self.api.create(alert.post_body)
            if result.status == ACCEPTED and result.alert_id:
                alert.alert_id = result.alert_id
            elif result.status in PERMANENT_FAILURES:
                alert.post_gave_up = True
                log.warning("넘겨받은 긴급 알림 보내기 실패 (%s), 다시 보내지 않음", result.status)
                return
            else:
                return  # 다음 차례에 다시
        if alert.response_body is None or alert.response_sent or alert.alert_id is None:
            return
        result = self.api.respond(alert.alert_id, alert.response_body)
        if result.status in (ACCEPTED, ALREADY_RESPONDED):
            alert.response_sent = True
        elif result.status in PERMANENT_FAILURES:
            alert.response_sent = True
            log.warning("넘겨받은 어르신 선택 보내기 실패 (%s), 다시 보내지 않음", result.status)
