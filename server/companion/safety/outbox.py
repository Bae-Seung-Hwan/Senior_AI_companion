"""B에 아직 다 보내지 못한 긴급 알림(명세 4-1)·어르신 선택(4-2)을 DB에 남긴다 (#18, companion/db.py).

SafetyConversation은 못 보낸 것을 메모리에 들고 30초마다 다시 보낸다(flow.py flush). 그런데 그 사이 서버가 다시
켜지면(배포·재시작) 메모리가 사라져서, 어르신이 넘어지셨는데 보호자에게 알림이 끝내 가지 않을 수 있었다
(docs/tech-stack.md 2장). 그래서:

- **못 보낸 것이 남아 있는 동안만** `companion.alert_outbox`에 한 줄을 둔다. 다 보내면 지운다.
  B가 바로 받으면(보통) 한 줄도 쓰지 않는다
- 줄마다 owner(서버를 켤 때마다 새 값)를 적는다. 다른 서버의 줄은 RecoveredAlerts가 넘겨받아 같은 request_id로 보낸다.
  B는 같은 request_id를 새로 만들지 않으므로(명세 공통 규칙), 두 서버가 함께 보내도 알림은 하나다
  - 서버를 켤 때: 다른 owner의 줄을 모두 넘겨받는다
  - 30초마다: 다른 owner의 줄 중 **STALE_AFTER 동안 아무도 고치지 않은 줄**도 넘겨받는다. 배포 중 새 서버가 켜진
    **뒤에** 옛 서버가 남기고 꺼진 줄 때문 (#98 B 리뷰 경우 1). 못 보낸 알림은 30초마다 다시 보내며 줄을 고쳐 쓰므로
    (updated_at), 오래 그대로인 줄은 맡은 서버가 꺼진 것이다

**두 서버가 한 줄을 같이 다룰 때** (배포 중: 옛 서버는 대화를 들고 있고, 새 서버는 줄을 넘겨받음, #98 B 리뷰 경우 2):
- 대화를 가진 서버(flow.py)는 keep()으로 **아는 것을 더하기만** 한다: alert_id·4-2는 비어 있을 때만 채우고, 보냄·그만둠은
  한 번 참이면 그대로. 주인(owner)은 바꾸지 않는다 (넘겨받은 서버에게서 도로 가져오지 않음)
- 넘겨받은 서버(RecoveredAlerts)는 메모리 사본을 들지 않고 **30초마다 DB에서 새로 읽어** 보낸다. 다 보냈어도 읽은 뒤에
  줄이 바뀌었으면(version) 지우지 않는다. 그 사이 옛 서버가 4-2를 더했을 수 있어서다. 다음 차례에 다시 읽어 4-2를 보낸다
- 대화를 가진 서버는 자기가 다 보냈으면 줄을 지운다. 4-2는 그 서버만 만들므로 더 보낼 것이 없다

DB에 쓰지 못해도 메모리에서 다시 보내기는 그대로 한다 (DB가 대화를 막지 않게).
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from ..clock import KST
from ..db import clean_json
from .b_client import ACCEPTED, ALREADY_RESPONDED, PERMANENT_FAILURES, AlertApi

log = logging.getLogger(__name__)

MAX_AGE = dt.timedelta(hours=24)  # 이보다 오래 못 보낸 알림은 버림 (사용량 기록 큐와 같은 임시값)
# 다른 서버의 줄이 이만큼 그대로면 맡은 서버가 꺼졌다고 보고 넘겨받음. 살아 있는 서버는 30초마다 고쳐 씀
STALE_AFTER = dt.timedelta(minutes=2)

_COLUMNS = "request_id, user_id, post_body, alert_id, post_gave_up, response_body, response_sent, created_at, version"
# 아는 것을 더하기만 함 (두 서버가 같은 줄을 고쳐도 서로 지우지 않게)
_MERGE = """
    alert_id = COALESCE(alert_outbox.alert_id, %(alert_id)s),
    post_gave_up = alert_outbox.post_gave_up OR %(post_gave_up)s,
    response_body = COALESCE(alert_outbox.response_body, %(response_body)s),
    response_sent = alert_outbox.response_sent OR %(response_sent)s,
    version = alert_outbox.version + 1,
    updated_at = now()
"""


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
    version: int = 0         # 줄을 고칠 때마다 1씩. 읽은 뒤 바뀌었는지 보려고

    @property
    def done(self) -> bool:  # flow._Alert.done과 같은 기준
        if self.post_gave_up:
            return True
        return self.alert_id is not None and (self.response_body is None or self.response_sent)


def _params(alert: PendingAlert, owner: str) -> dict:
    return {
        "request_id": alert.request_id, "user_id": alert.user_id, "owner": owner,
        "post_body": Jsonb(clean_json(alert.post_body)), "alert_id": alert.alert_id,
        "post_gave_up": alert.post_gave_up,
        "response_body": Jsonb(clean_json(alert.response_body)) if alert.response_body else None,
        "response_sent": alert.response_sent,
    }


class AlertOutbox:
    def __init__(self, db, *, owner: str | None = None):
        self.db = db
        self.owner = owner or uuid.uuid4().hex

    # --- 대화를 가진 서버 (flow.py) ---

    def keep(self, alert: PendingAlert) -> bool:
        """아직 못 보낸 것이 있는 알림을 남기거나, 아는 것을 더한다. 줄의 주인은 바꾸지 않는다. 못 쓰면 False."""
        try:
            with self.db.connection() as conn:
                conn.execute(
                    f"""
                    INSERT INTO companion.alert_outbox
                        (request_id, user_id, owner, post_body, alert_id, post_gave_up, response_body, response_sent)
                    VALUES (%(request_id)s, %(user_id)s, %(owner)s, %(post_body)s, %(alert_id)s, %(post_gave_up)s,
                            %(response_body)s, %(response_sent)s)
                    ON CONFLICT (request_id) DO UPDATE SET {_MERGE}
                    """,
                    _params(alert, self.owner),
                )
            return True
        except Exception as e:  # noqa: BLE001 - 메모리에서 다시 보내기는 그대로 함
            log.warning("못 보낸 긴급 알림을 DB에 남기지 못함: %s", type(e).__name__)
            return False

    def forget(self, request_id: str) -> None:
        """다 보낸 알림의 줄을 지운다 (대화를 가진 서버가 다 보냈을 때. 4-2는 그 서버만 만들어서 남은 것이 없음)."""
        try:
            with self.db.connection() as conn:
                conn.execute("DELETE FROM companion.alert_outbox WHERE request_id = %s", (request_id,))
        except Exception as e:  # noqa: BLE001 - 남아 있으면 넘겨받은 서버가 한 번 더 보냄 (같은 request_id라 괜찮음)
            log.warning("보낸 긴급 알림을 DB에서 지우지 못함: %s", type(e).__name__)

    # --- 넘겨받은 서버 (RecoveredAlerts) ---

    def adopt(self, stale_after: dt.timedelta | None = None) -> int:
        """다른 owner의 줄을 넘겨받는다. 넘겨받은 수.

        stale_after가 없으면 다른 owner의 줄을 모두 (서버를 켤 때), 있으면 그동안 아무도 고치지 않은 줄만 (30초마다).
        """
        with self.db.connection() as conn:
            return conn.execute(
                """
                UPDATE companion.alert_outbox SET owner = %s
                 WHERE owner <> %s AND (%s::interval IS NULL OR updated_at < now() - %s::interval)
                """,
                (self.owner, self.owner, stale_after, stale_after),
            ).rowcount

    def mine(self) -> list[PendingAlert]:
        """이 서버가 맡은 줄 (먼저 생긴 알림부터). 넘겨받은 서버는 메모리 사본 없이 매번 여기서 읽는다."""
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM companion.alert_outbox WHERE owner = %s ORDER BY created_at, request_id",
                (self.owner,),
            ).fetchall()
        return [PendingAlert(**r) for r in rows]

    def update(self, alert: PendingAlert) -> None:
        """보낸 결과를 더한다 (줄이 없으면 만들지 않음: 대화를 가진 서버가 다 보내고 지운 줄을 되살리지 않게)."""
        with self.db.connection() as conn:
            conn.execute(
                f"UPDATE companion.alert_outbox SET {_MERGE} WHERE request_id = %(request_id)s",
                _params(alert, self.owner),
            )

    def forget_if_unchanged(self, alert: PendingAlert) -> bool:
        """읽은 뒤 아무도 고치지 않았으면 지운다. 지웠으면(또는 이미 없으면) True."""
        with self.db.connection() as conn:
            deleted = conn.execute(
                "DELETE FROM companion.alert_outbox WHERE request_id = %s AND version = %s",
                (alert.request_id, alert.version),
            ).rowcount
            if deleted:
                return True
            return conn.execute("SELECT 1 FROM companion.alert_outbox WHERE request_id = %s",
                                (alert.request_id,)).fetchone() is None


class RecoveredAlerts:
    """꺼진 서버가 못 보내고 남긴 알림을 다시 보낸다. 서버의 30초 주기(api_server.py flush_forever)가 부른다.

    flow.py의 _post·_patch와 같은 규칙: 4-1이 먼저 가야 4-2를 보내고, 다시 보내도 같은 4xx면 그만둔다.
    """

    def __init__(self, outbox: AlertOutbox, api: AlertApi, *, clock=lambda: dt.datetime.now(KST)):
        self.outbox = outbox
        self.api = api
        self.clock = clock

    def adopt(self, stale_after: dt.timedelta | None = None) -> int:
        """넘겨받은 알림 수. DB를 쓰지 못하면 0 (다음 차례에 다시)."""
        try:
            found = self.outbox.adopt(stale_after)
        except Exception as e:  # noqa: BLE001
            log.error("꺼진 서버가 남긴 긴급 알림을 넘겨받지 못함: %s", type(e).__name__)
            return 0
        if found:
            log.warning("꺼진 서버가 못 보낸 긴급 알림 %d개를 넘겨받아 다시 보냄", found)
        return found

    def flush(self) -> int:
        """늦게 꺼진 서버의 줄도 넘겨받고(STALE_AFTER), 맡은 줄을 DB에서 새로 읽어 보낸다. 아직 못 보낸 수."""
        self.adopt(STALE_AFTER)
        try:
            alerts = self.outbox.mine()
        except Exception as e:  # noqa: BLE001
            log.error("넘겨받은 긴급 알림을 읽지 못함: %s", type(e).__name__)
            return 0
        now = self.clock()
        left = 0
        for alert in alerts:
            try:
                left += self._one(alert, now)
            except Exception as e:  # noqa: BLE001 - 한 알림의 오류가 다른 알림을 막지 않게
                log.error("넘겨받은 긴급 알림 다시 보내기 실패: %s", type(e).__name__)
                left += 1
        return left

    def _one(self, alert: PendingAlert, now: dt.datetime) -> int:
        if alert.created_at is not None and now - alert.created_at > MAX_AGE:
            log.warning("긴급 알림을 24시간 동안 못 보내서 버림")
            self.outbox.forget(alert.request_id)
            return 0
        self._send(alert)
        if alert.done and self.outbox.forget_if_unchanged(alert):
            return 0
        # 못 다 보냈거나, 읽은 뒤 대화를 가진 서버가 무언가(4-2)를 더함 → 보낸 결과만 더해 두고 다음 차례에 다시 읽음
        self.outbox.update(alert)
        return 1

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
