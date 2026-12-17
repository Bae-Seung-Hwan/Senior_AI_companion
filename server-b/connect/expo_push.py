"""Expo Push 발송과 기기별 수신 결과. 로그와 발송 기록에 푸시 내용은 남기지 않는다."""

import json
import re
import time
from concurrent.futures import Future
from datetime import UTC, datetime
from http.client import HTTPException
from threading import BoundedSemaphore, Thread
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .errors import invalid
from .push import ExpoAttempt, Push, Sender, SendResult

_API = "https://exp.host/--/api/v2/push/"
_TOKEN = re.compile(r"Expo(?:nent)?PushToken\[[A-Za-z0-9_-]{1,192}\]")
_INVALID = "DeviceNotRegistered"
_INLINE_CALLS = BoundedSemaphore(8)
QUICK_TIMEOUT = 1.5  # 요청 안 긴급 푸시의 호출당 마감 (A의 safety 타임아웃 5초 안에 응답하려고)


def retry_later(result: SendResult) -> bool:
    """알림 스레드가 다시 보내면 될 실패: 발송 전 마감 초과·429·5xx."""
    code = result.error_code or ""
    return not result.ok and (code in ("EXPO_DEADLINE", "EXPO_HTTP_429")
                              or re.fullmatch(r"EXPO_HTTP_5\d\d", code) is not None)


def register(conn, user_id: int, platform, token) -> None:
    if platform not in ("ios", "android"):
        raise invalid("platform은 ios 또는 android여야 합니다")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise invalid("Expo 푸시 토큰 형식이 아닙니다")
    conn.execute(
        """INSERT INTO push_tokens (user_id, platform, token, last_seen_at)
           VALUES (%s, %s, %s, clock_timestamp())
           ON CONFLICT (token) DO UPDATE SET user_id = EXCLUDED.user_id, platform = EXCLUDED.platform,
              last_seen_at = clock_timestamp(), revoked_at = NULL""",
        (user_id, platform, token),
    )


class ExpoRequestError(Exception):
    pass


def _error(item: dict, fallback: str) -> str:
    details = item.get("details")
    code = details.get("error") if isinstance(details, dict) else None
    return code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", code) else fallback


class ExpoSender:
    needs_tokens = True

    def __init__(self, access_token: str | None = None):
        self.headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if access_token:
            self.headers["Authorization"] = f"Bearer {access_token}"

    def _post(self, path: str, payload, *, timeout: float = 3, retry: bool = True):
        request = Request(_API + path, json.dumps(payload, ensure_ascii=False).encode(), self.headers, method="POST")
        for attempt in range(2 if retry else 1):
            try:
                with urlopen(request, timeout=timeout) as response:
                    result = json.load(response)
                if not isinstance(result, dict) or "data" not in result:
                    raise ExpoRequestError("EXPO_BAD_RESPONSE")
                return result["data"]
            except HTTPError as exc:
                status = exc.code
                exc.close()
                if attempt or not retry or not (status == 429 or 500 <= status < 600):
                    raise ExpoRequestError(f"EXPO_HTTP_{status}") from None
                time.sleep(0.5)
            except (URLError, OSError, HTTPException, ValueError):
                # 타임아웃 후에는 요청을 받았는지 알 수 없어 같은 푸시를 다시 보내지 않는다.
                raise ExpoRequestError("EXPO_UNCONFIRMED") from None

    def _post_before(self, payload, deadline: float):
        if deadline <= time.monotonic() or not _INLINE_CALLS.acquire(blocking=False):
            raise ExpoRequestError("EXPO_DEADLINE")
        result = Future()

        def post():
            try:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise ExpoRequestError("EXPO_DEADLINE")
                result.set_result(self._post("send", payload, timeout=left, retry=False))
            except Exception as exc:  # noqa: BLE001 - propagate to the caller
                result.set_exception(exc)
            finally:
                _INLINE_CALLS.release()

        try:
            Thread(target=post, name="expo-inline-send", daemon=True).start()
        except RuntimeError:
            _INLINE_CALLS.release()
            raise ExpoRequestError("EXPO_DEADLINE") from None
        try:
            return result.result(timeout=max(0, deadline - time.monotonic()))
        except TimeoutError:
            # Expo may have received the request. Sending it again could duplicate the notification.
            raise ExpoRequestError("EXPO_UNCONFIRMED") from None

    def send(self, push: Push, *, started_at: datetime | None = None, deadline: float | None = None) -> SendResult:
        """deadline(time.monotonic 기준)이 있으면 요청 안의 발송: 호출마다 최대 QUICK_TIMEOUT, 재시도 없음."""
        started_at = started_at if started_at is not None else datetime.now(UTC)
        tickets: list[tuple[str, str]] = []
        invalid_tokens: list[str] = []
        failure = "NO_PUSH_TOKEN"
        message = {
            "title": push.title, "body": push.body, "data": push.data, "sound": "default",
            "channelId": "urgent" if push.urgent else "normal",
            "priority": "high" if push.urgent else "default",
        }
        if push.urgent:
            message["interruptionLevel"] = "time-sensitive"
        if push.data.get("type") == "todo_reminder":
            message["ttl"] = 10 * 60
        if push.data.get("type") == "guardian_alert":
            message["ttl"] = 30 * 60

        for offset in range(0, len(push.tokens), 100):
            tokens = push.tokens[offset:offset + 100]
            try:
                if deadline is None:
                    items = self._post("send", [{**message, "to": token} for token in tokens])
                else:
                    items = self._post_before([{**message, "to": token} for token in tokens],
                                              min(deadline, time.monotonic() + QUICK_TIMEOUT))
                if not isinstance(items, list) or len(items) != len(tokens):
                    raise ExpoRequestError("EXPO_BAD_TICKETS")
            except ExpoRequestError as exc:
                failure = str(exc)
                if failure == "EXPO_UNCONFIRMED":
                    break
                continue
            for item, token in zip(items, tokens, strict=True):
                if not isinstance(item, dict):
                    failure = "EXPO_BAD_TICKETS"
                    continue
                if item.get("status") == "ok" and isinstance(item.get("id"), str) and item["id"]:
                    tickets.append((item["id"], token))
                    continue
                failure = _error(item, "EXPO_TICKET_ERROR")
                if failure == _INVALID:
                    invalid_tokens.append(token)

        outcome = ExpoAttempt(started_at, tuple(tickets), tuple(invalid_tokens))
        if tickets:
            return SendResult(True, provider_message_id=tickets[0][0], expo=outcome)
        return SendResult(False, failure, expo=outcome)

    def check_receipts(self, conn, now: datetime) -> None:
        with conn.transaction():
            conn.execute(
                """UPDATE expo_push_receipts SET checked_at = %s, error_code = 'EXPO_RECEIPT_EXPIRED'
                   WHERE checked_at IS NULL AND sent_at <= %s - interval '24 hours'""",
                (now, now),
            )
            pending = conn.execute(
                """SELECT ticket_id, delivery_id, push_token_id, sent_at FROM expo_push_receipts
                   WHERE checked_at IS NULL AND next_check_at <= %s
                   ORDER BY next_check_at, ticket_id LIMIT 300 FOR UPDATE SKIP LOCKED""",
                (now,),
            ).fetchall()
            if not pending:
                return
            ids = [row["ticket_id"] for row in pending]
            conn.execute(
                "UPDATE expo_push_receipts SET next_check_at = %s + interval '5 minutes' WHERE ticket_id = ANY(%s)",
                (now, ids),
            )
        try:
            receipts = self._post("getReceipts", {"ids": ids})
        except ExpoRequestError:
            return  # 조회만 다음 차례에 재시도한다.
        if not isinstance(receipts, dict):
            return

        delivery_ids = sorted({row["delivery_id"] for row in pending})
        with conn.transaction():
            # 한 발송의 티켓을 서로 다른 워커가 나눠 조회해도 마지막 결과가 전체 상태를 확정한다.
            conn.execute(
                "SELECT id FROM notification_deliveries WHERE id = ANY(%s) ORDER BY id FOR NO KEY UPDATE",
                (delivery_ids,),
            ).fetchall()
            for row in pending:
                item = receipts.get(row["ticket_id"])
                if not isinstance(item, dict) or item.get("status") not in ("ok", "error"):
                    continue
                error = _error(item, "EXPO_RECEIPT_ERROR") if item["status"] == "error" else None
                updated = conn.execute(
                    """UPDATE expo_push_receipts SET checked_at = %s, error_code = %s
                       WHERE ticket_id = %s AND checked_at IS NULL
                         AND next_check_at = %s + interval '5 minutes'""",
                    (now, error, row["ticket_id"], now),
                )
                if updated.rowcount and error == _INVALID:
                    conn.execute(
                        """UPDATE push_tokens SET revoked_at = %s WHERE id = %s
                           AND revoked_at IS NULL AND last_seen_at <= %s""",
                        (now, row["push_token_id"], row["sent_at"]),
                    )
            conn.execute(
                """UPDATE notification_deliveries d SET status = 'failed', error_code = 'EXPO_RECEIPTS_FAILED'
                   WHERE d.id = ANY(%s) AND d.subject_type = 'alert' AND d.status = 'sent'
                     AND EXISTS (SELECT 1 FROM expo_push_receipts r WHERE r.delivery_id = d.id)
                     AND NOT EXISTS (
                         SELECT 1 FROM expo_push_receipts r WHERE r.delivery_id = d.id
                         AND (r.checked_at IS NULL OR r.error_code IS NULL OR r.error_code = 'EXPO_RECEIPT_EXPIRED')
                     )""",
                (delivery_ids,),
            )


def send_push(conn, sender: Sender, push: Push, deadline: float | None = None) -> SendResult:
    if isinstance(sender, ExpoSender):
        with conn.transaction():
            started_at = conn.execute("SELECT clock_timestamp() AS started_at").fetchone()["started_at"]
        return sender.send(push, started_at=started_at, deadline=deadline)
    return sender.send(push)


def record_attempt(conn, delivery_id: int, result: SendResult) -> None:
    attempt = result.expo
    if attempt is None:
        return
    for ticket, token in attempt.tickets:
        conn.execute(
            """INSERT INTO expo_push_receipts (ticket_id, delivery_id, push_token_id, sent_at, next_check_at)
               SELECT %s, d.id, p.id, %s, %s + interval '15 minutes'
               FROM notification_deliveries d CROSS JOIN push_tokens p
               WHERE d.id = %s AND p.token = %s ON CONFLICT (ticket_id) DO NOTHING""",
            (ticket, attempt.started_at, attempt.started_at, delivery_id, token),
        )
    if attempt.invalid_tokens:
        conn.execute(
            """UPDATE push_tokens p SET revoked_at = clock_timestamp() FROM notification_deliveries d
               WHERE d.id = %s AND p.user_id = d.recipient_id AND p.token = ANY(%s)
                 AND p.revoked_at IS NULL AND p.last_seen_at <= %s""",
            (delivery_id, list(attempt.invalid_tokens), attempt.started_at),
        )
