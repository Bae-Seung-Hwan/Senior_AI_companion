"""할 일 알림 보내기 (#47). B 서버 안의 스레드 (docs/tech-stack.md 3장: 시연까지는 Worker 대신 스레드).

FLUSH_EVERY마다:
1. (TOP_UP_EVERY마다) 시각이 있는 할 일의 오늘·내일 회차에 정한 시각 줄을 채움 (날이 바뀌면 다음 날 줄이 생김)
2. 보낼 때가 된 줄(`scheduled`, `scheduled_at <= 지금`)을 하나씩 잠그고(`FOR UPDATE SKIP LOCKED`, 서버가 둘이어도 한 번만)
   보내거나 버림:
   - 지운 할 일, 끝낸 회차 → 버림 (`canceled`)
   - STALE_AFTER보다 늦음 (서버가 꺼져 있었음) → 버림. 몇 시간 늦은 "약 드실 시간이에요"는 두 번 드시게 할 수 있어서
   - 다시 알림이 방해 금지 시간에 걸림 → 버림 (#77 정할 것 4, 23:10 다시 알림이 아침에 가면 아침 약으로 읽힘)
   - 정한 시각 알림은 방해 금지 시간이어도 보냄 (어르신이 직접 정한 시각, 정할 것 4)
3. 보낸 줄은 `sent` + 발송 기록(`notification_deliveries`, subject_type `reminder`). 정한 시각 알림이면 10분 뒤 다시 알림 줄

실제로 보내는 것은 Sender가 함. 지금은 로그만 남기는 LogSender (Expo 계정·기기 푸시 토큰이 생기면 Expo 푸시 API로).
로그에는 할 일 제목(약 이름)을 남기지 않음.
"""

import logging
import threading
import traceback
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

import psycopg
from psycopg.rows import dict_row

from . import reminders
from .errors import ApiError
from .ids import to_ref
from .occurrences import clock_of
from .speech import reminder_message
from .users import load_user

log = logging.getLogger(__name__)

FLUSH_EVERY = 30.0  # 초
TOP_UP_EVERY = timedelta(minutes=10)
STALE_AFTER = timedelta(minutes=30)
BATCH = 100  # 한 번에 보내는 최대 줄 수 (나머지는 다음 차례)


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
        log.info("할 일 알림 (로그만): user=u_%s reminder=%s kind=%s tokens=%d", push.user_id,
                 push.data.get("reminder_id"), push.data.get("reminder_kind"), len(push.tokens))
        return SendResult(ok=True)


_DUE_ROW = """
SELECT r.id, r.todo_id, r.occurrence_date, r.scheduled_at, r.kind AS reminder_kind,
       t.user_id, t.kind, t.title, t.time, t.time_hint, t.deleted_at,
       EXISTS (SELECT 1 FROM todo_completions c
                WHERE c.todo_id = r.todo_id AND c.occurrence_date = r.occurrence_date) AS completed
  FROM reminders r JOIN todos t ON t.id = r.todo_id
 WHERE r.status = 'scheduled' AND r.scheduled_at <= %s
 ORDER BY r.scheduled_at, r.id
 LIMIT 1
   FOR UPDATE OF r SKIP LOCKED
"""


class Notifier:
    def __init__(self, database_url: str, sender: Sender, every: float = FLUSH_EVERY):
        self.database_url = database_url
        self.sender = sender
        self.every = every
        self._last_top_up: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ─── 스레드 ───

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="notifier", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.wait(self.every):
            try:
                self.run_once(datetime.now(UTC))
            except Exception as e:  # noqa: BLE001 - 한 번 실패해도 다음 차례에 다시
                log.error("알림 차례 실패 (%s)\n%s", type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))

    # ─── 한 차례 ───

    def run_once(self, now: datetime) -> dict:
        counts = {"planned": 0, "sent": 0, "failed": 0, "dropped": 0}
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            if self._last_top_up is None or now - self._last_top_up >= TOP_UP_EVERY:
                counts["planned"] = top_up(conn, now)
                conn.commit()
                self._last_top_up = now
            for _ in range(BATCH):
                with conn.transaction():
                    row = conn.execute(_DUE_ROW, (now,)).fetchone()
                    if row is None:
                        break
                    counts[self._handle(conn, row, now)] += 1
        if any(counts.values()):
            log.info("할 일 알림: %s", counts)
        return counts

    def _handle(self, conn, row: dict, now: datetime) -> str:
        def drop(why: str) -> str:
            conn.execute("UPDATE reminders SET status = 'canceled' WHERE id = %s", (row["id"],))
            log.info("할 일 알림 버림: reminder=r_%s (%s)", row["id"], why)
            return "dropped"

        if row["deleted_at"] is not None:
            return drop("지운 할 일")
        if row["completed"]:
            return drop("끝낸 회차")
        if now - row["scheduled_at"] > STALE_AFTER:
            return drop("너무 늦음")
        try:
            user = load_user(conn, to_ref("u", row["user_id"]))
        except ApiError:
            return drop("없는 사용자")
        if row["reminder_kind"] == "repeat" and user.is_quiet(now.astimezone(user.tz).time()):
            return drop("방해 금지 시간의 다시 알림")
        clock = clock_of(row, user)
        if clock is None:  # 시각을 지운 뒤 남은 줄 (고치기가 취소하지만 한 번 더)
            return drop("시각 없음")

        tokens = tuple(r["token"] for r in conn.execute(
            "SELECT token FROM push_tokens WHERE user_id = %s AND revoked_at IS NULL ORDER BY id", (user.id,)))
        if not tokens and self.sender.needs_tokens:
            result = SendResult(ok=False, error_code="NO_PUSH_TOKEN")
        else:
            msg = reminder_message(row["kind"], row["title"], clock, row["time_hint"], row["reminder_kind"])
            push = Push(user.id, tokens, msg.title, msg.body, {
                "type": "todo_reminder",
                "reminder_id": to_ref("r", row["id"]),
                "reminder_kind": row["reminder_kind"],
                "todo_id": to_ref("t", row["todo_id"]),
                "todo_kind": row["kind"],
                "occurrence_date": row["occurrence_date"].isoformat(),
            })
            try:
                result = self.sender.send(push)
            except Exception as e:  # noqa: BLE001 - 보내는 쪽 오류는 그 줄만 실패로
                log.warning("할 일 알림 보내기 실패: reminder=r_%s (%s)", row["id"], type(e).__name__)
                result = SendResult(ok=False, error_code="SEND_ERROR")

        status = "sent" if result.ok else "failed"
        conn.execute("UPDATE reminders SET status = %s, sent_at = %s WHERE id = %s",
                     (status, now if result.ok else None, row["id"]))
        conn.execute(
            """
            INSERT INTO notification_deliveries (recipient_id, channel, subject_type, subject_id, status,
                                                 provider_message_id, error_code, sent_at)
            VALUES (%s, 'push', 'reminder', %s, %s, %s, %s, %s)
            """,
            (user.id, row["id"], status, result.provider_message_id, result.error_code, now if result.ok else None),
        )
        if result.ok and row["reminder_kind"] == "due":
            reminders.add_repeat(conn, row["todo_id"], row["occurrence_date"], now + reminders.REPEAT_AFTER)
        return status


def top_up(conn, now: datetime) -> int:
    """시각이 있는 할 일마다 오늘·내일 회차의 정한 시각 줄을 채움. 만든 줄 수."""
    todos = conn.execute(
        """
        SELECT t.id, t.user_id, t.date, t.time, t.time_hint, t.repeat_freq, t.repeat_weekdays, t.repeat_until
          FROM todos t JOIN users u ON u.id = t.user_id
         WHERE t.deleted_at IS NULL AND u.deleted_at IS NULL
           AND (t.time IS NOT NULL OR t.time_hint IS NOT NULL)
           AND (t.repeat_freq IS NOT NULL OR t.date >= %s::date - 1)
           AND (t.repeat_until IS NULL OR t.repeat_until >= %s::date - 1)
         ORDER BY t.user_id, t.id
        """,
        (now, now),
    ).fetchall()
    made = 0
    users: dict = {}
    for todo in todos:
        uid = todo["user_id"]
        if uid not in users:
            try:
                users[uid] = load_user(conn, to_ref("u", uid))
            except ApiError:
                users[uid] = None
        if users[uid] is not None:
            made += reminders.plan(conn, todo, users[uid], now)
    return made
