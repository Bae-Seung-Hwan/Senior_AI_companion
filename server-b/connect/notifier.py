"""할 일 알림 보내기 (#47)와 긴급 알림의 기다리던 줄 보내기 (#49, alerts.run_due). B 서버 안의 스레드 (docs/tech-stack.md 3장: 시연까지는 Worker 대신 스레드).

FLUSH_EVERY마다:
1. (TOP_UP_EVERY마다) 시각이 있는 할 일의 오늘·내일 회차에 정한 시각 줄을 채움 (날이 바뀌면 다음 날 줄이 생김)
2. 보낼 때가 된 줄(`scheduled`, `scheduled_at <= 지금`)을 하나씩 잠그고(`FOR UPDATE SKIP LOCKED`, 서버가 둘이어도 한 번만)
   보내거나 버림:
   - 지운 할 일, 끝낸 회차 → 버림 (`canceled`)
   - STALE_AFTER보다 늦음 (서버가 꺼져 있었음) → 버림. 몇 시간 늦은 "약 드실 시간이에요"는 두 번 드시게 할 수 있어서
   - 다시 알림이 방해 금지 시간에 걸림 → 버림 (#77 정할 것 4, 23:10 다시 알림이 아침에 가면 아침 약으로 읽힘)
   - 정한 시각 알림은 방해 금지 시간이어도 보냄 (어르신이 직접 정한 시각, 정할 것 4)
3. 보내기로 한 줄은 **보내기 전에** `sent` + 발송 기록(`notification_deliveries`, subject_type `reminder`, `queued`)을
   커밋하고 나서 보냄. 보낸 뒤 발송 기록을 `sent`/`failed`로 고치고, 정한 시각 알림을 보냈으면 10분 뒤 다시 알림 줄.
   보내기가 실패하면 줄도 `failed`. 보낸 뒤 DB 오류가 나도 줄은 이미 `sent`라 다시 보내지 않음 (최대 한 번: 약 알림이
   두 번 가면 두 번 드실 수 있어서). 서버가 보내는 도중 꺼지면 발송 기록이 `queued`로 남음 (보냈는지 모름)

오류는 한 할 일·한 줄에서 끝냄: 채우기는 할 일마다 savepoint, 보내기는 줄마다 트랜잭션. 채우기가 실패해도 보내기는 함.
준비하다 오류가 난 줄은 보내지 않고 `failed`. 로그에는 id와 예외 종류만 남김 (예외 메시지에 제목·원문이 섞일 수 있어서)

실제로 보내는 것은 Sender가 함. Expo 발송 모드에서는 기기별 수신 결과도 조회함.
로그에는 할 일 제목(약 이름)을 남기지 않음.
"""

import logging
import threading
import traceback
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.rows import dict_row

from . import alerts, reminders, report_delivery
from .errors import ApiError
from .expo_push import ExpoSender, record_attempt, send_push
from .ids import to_ref
from .occurrences import clock_of
from .push import LogSender, Push, Sender, SendResult
from .speech import reminder_message
from .users import load_user

log = logging.getLogger(__name__)

FLUSH_EVERY = 30.0  # 초
TOP_UP_EVERY = timedelta(minutes=10)
STALE_AFTER = timedelta(minutes=30)
BATCH = 100  # 한 번에 보내는 최대 줄 수 (나머지는 다음 차례)


_DUE_ROW = """
SELECT r.id, r.todo_id, r.occurrence_date, r.scheduled_at, r.kind AS reminder_kind,
       t.user_id, t.kind, t.title, t.time, t.time_hint, t.deleted_at,
       EXISTS (SELECT 1 FROM todo_completions c
                WHERE c.todo_id = r.todo_id AND c.occurrence_date = r.occurrence_date) AS completed
  FROM reminders r JOIN todos t ON t.id = r.todo_id
 WHERE r.status = 'scheduled' AND r.scheduled_at <= %s AND NOT (r.id = ANY(%s::bigint[]))
 ORDER BY r.scheduled_at, r.id
 LIMIT 1
   FOR UPDATE OF r SKIP LOCKED
"""


@dataclass(frozen=True)
class Claim:
    """보내기로 하고 커밋한 줄 (reminders는 이미 `sent`, 발송 기록은 `queued`)."""

    push: Push
    delivery_id: int


def _fail(e: BaseException) -> str:
    """로그에 남길 오류: 예외 종류만 (메시지에 제목·본문·원문이 섞일 수 있어서)."""
    return type(e).__name__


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
                log.error("알림 차례 실패 (%s)\n%s", _fail(e), "".join(traceback.format_tb(e.__traceback__)))

    # ─── 한 차례 ───

    def run_once(self, now: datetime) -> dict:
        counts = {"planned": 0, "sent": 0, "failed": 0, "dropped": 0}
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            if self._last_top_up is None or now - self._last_top_up >= TOP_UP_EVERY:
                try:
                    counts["planned"] = top_up(conn, now)
                    conn.commit()
                except Exception as e:  # noqa: BLE001 - 채우기가 안 돼도 이미 있는 줄은 보냄
                    conn.rollback()
                    log.error("할 일 알림 채우기 실패 (%s)", _fail(e))
                self._last_top_up = now  # 실패해도 30초마다 되풀이하지 않고 TOP_UP_EVERY 뒤에 다시
            skip: list[int] = []  # 이번 차례에 준비하다 실패한 줄 (같은 줄을 또 고르지 않게)
            for _ in range(BATCH):
                if conn.broken:
                    break
                row = None
                try:
                    with conn.transaction():
                        row = conn.execute(_DUE_ROW, (now, skip)).fetchone()
                        if row is None:
                            break
                        claim = self._claim(conn, row, now)
                except Exception as e:  # noqa: BLE001 - 한 줄의 오류가 다른 사람의 알림을 막지 않게
                    if row is None:  # 고르는 것부터 안 됨 (DB 연결 등): 이번 차례는 그만
                        log.error("할 일 알림 고르기 실패 (%s)", _fail(e))
                        break
                    log.error("할 일 알림 준비 실패: reminder=r_%s (%s)", row["id"], _fail(e))
                    skip.append(row["id"])
                    self._give_up(conn, row["id"])
                    counts["failed"] += 1
                    continue
                if isinstance(claim, str):
                    counts[claim] += 1
                else:
                    counts[self._send(conn, row, claim, now)] += 1
            # 긴급 알림의 기다리던 줄 (5분 뒤 재알림, 방해 금지로 미룬 medium 알림·후속 푸시, #49)
            if not conn.broken:
                try:
                    for k, n in alerts.run_due(conn, self.sender, now).items():
                        counts[f"alert_{k}"] = n
                except Exception as e:  # noqa: BLE001 - 할 일 알림과 따로
                    log.error("긴급 알림 차례 실패 (%s)", _fail(e))
            # 로그 발송기는 예약을 소비하지 않음. 앱 공개는 실제 발송 작업에서 처리.
            if not conn.broken and not isinstance(self.sender, LogSender):
                # 앞 단계가 남긴 트랜잭션을 닫음: 열린 채면 요약 발송의 트랜잭션이 savepoint가 되어
                # "푸시 전에 공개"가 커밋되지 않은 채 푸시가 나가고, 어르신 행 잠금도 끝까지 잡힘 (#123 리뷰)
                try:
                    conn.commit()
                    for k, n in report_delivery.run_due(conn, self.sender, now, BATCH).items():
                        if n:
                            counts[f"report_{k}"] = n
                except Exception as e:  # noqa: BLE001 - 앞 단계의 집계 로그가 남게
                    log.error("요약 발송 차례 실패 (%s)", _fail(e))
            if not conn.broken and isinstance(self.sender, ExpoSender):
                conn.commit()  # 영수증 잠금을 커밋해 풀고 나서 Expo를 부르도록
                try:
                    self.sender.check_receipts(conn, now)
                except psycopg.Error as e:
                    log.error("푸시 영수증 처리 실패 (%s)", _fail(e))
        if any(counts.values()):
            log.info("알림: %s", counts)
        return counts

    def _claim(self, conn, row: dict, now: datetime) -> str | Claim:
        """잠근 줄을 버리거나(`dropped`) 실패로 적거나(`failed`), 보내기로 함: 줄을 먼저 `sent`로 적고 발송 기록을
        `queued`로 넣음. 이 트랜잭션이 커밋된 뒤에야 보내서, 보낸 뒤에 무슨 오류가 나도 같은 줄을 또 보내지 않음."""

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
        # 스레드가 도는 시각(now)이 아니라 정한 시각으로 봄: snooze가 받아 준 기준과 같게.
        # 21:59:50으로 받아 준 다시 알림을 22:00:10에 처리하면서 버리지 않게 (#90 A 재리뷰)
        if row["reminder_kind"] == "repeat" and user.is_quiet(row["scheduled_at"].astimezone(user.tz).time()):
            return drop("방해 금지 시간의 다시 알림")
        clock = clock_of(row, user)
        if clock is None:  # 시각을 지운 뒤 남은 줄 (고치기가 취소하지만 한 번 더)
            return drop("시각 없음")

        tokens = tuple(r["token"] for r in conn.execute(
            "SELECT token FROM push_tokens WHERE user_id = %s AND revoked_at IS NULL ORDER BY id", (user.id,)))
        if not tokens and self.sender.needs_tokens:
            conn.execute("UPDATE reminders SET status = 'failed' WHERE id = %s", (row["id"],))
            self._record(conn, user.id, row["id"], "failed", error_code="NO_PUSH_TOKEN")
            return "failed"

        msg = reminder_message(row["kind"], row["title"], clock, row["time_hint"], row["reminder_kind"])
        push = Push(user.id, tokens, msg.title, msg.body, {
            "type": "todo_reminder",
            "reminder_id": to_ref("r", row["id"]),
            "reminder_kind": row["reminder_kind"],
            "todo_id": to_ref("t", row["todo_id"]),
            "todo_kind": row["kind"],
            "occurrence_date": row["occurrence_date"].isoformat(),
        })
        conn.execute("UPDATE reminders SET status = 'sent', sent_at = %s WHERE id = %s", (now, row["id"]))
        return Claim(push, self._record(conn, user.id, row["id"], "queued"))

    def _send(self, conn, row: dict, claim: Claim, now: datetime) -> str:
        """커밋한 뒤 보내고 결과를 적음. 여기서 나는 오류는 이 줄에서 끝냄 (줄은 이미 `sent`라 다시 고르지 않음)."""
        try:
            result = send_push(conn, self.sender, claim.push)
        except Exception as e:  # noqa: BLE001 - 보내는 쪽 오류는 그 줄만 실패로
            log.warning("할 일 알림 보내기 실패: reminder=r_%s (%s)", row["id"], _fail(e))
            result = SendResult(ok=False, error_code="SEND_ERROR")
        status = "sent" if result.ok else "failed"
        try:
            with conn.transaction():
                record_attempt(conn, claim.delivery_id, result)
                conn.execute(
                    "UPDATE notification_deliveries SET status = %s, provider_message_id = %s, error_code = %s,"
                    " sent_at = %s WHERE id = %s",
                    (status, result.provider_message_id, result.error_code, now if result.ok else None,
                     claim.delivery_id),
                )
                if not result.ok:
                    conn.execute("UPDATE reminders SET status = 'failed', sent_at = NULL WHERE id = %s", (row["id"],))
                elif row["reminder_kind"] == "due":
                    reminders.add_repeat(conn, row["todo_id"], row["occurrence_date"], now + reminders.REPEAT_AFTER)
        except Exception as e:  # noqa: BLE001 - 보낸 뒤라 다시 보내지 않음 (최대 한 번)
            log.error("할 일 알림 보낸 뒤 기록 실패: reminder=r_%s ok=%s (%s)", row["id"], result.ok, _fail(e))
        return status

    def _give_up(self, conn, reminder_id: int) -> None:
        """준비하다 오류가 난 줄은 보내지 않았으니 `failed`로 (다음 차례마다 같은 오류를 되풀이하지 않게)."""
        try:
            with conn.transaction():
                conn.execute("UPDATE reminders SET status = 'failed' WHERE id = %s AND status = 'scheduled'",
                             (reminder_id,))
        except Exception as e:  # noqa: BLE001
            log.error("할 일 알림 실패 기록도 실패: reminder=r_%s (%s)", reminder_id, _fail(e))

    @staticmethod
    def _record(conn, user_id: int, reminder_id: int, status: str, error_code: str | None = None) -> int:
        return conn.execute(
            """
            INSERT INTO notification_deliveries (recipient_id, channel, subject_type, subject_id, status, error_code)
            VALUES (%s, 'push', 'reminder', %s, %s, %s)
            RETURNING id
            """,
            (user_id, reminder_id, status, error_code),
        ).fetchone()["id"]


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
        try:
            with conn.transaction():  # 할 일마다 savepoint: 하나가 실패해도 나머지는 채움
                if uid not in users:
                    try:
                        users[uid] = load_user(conn, to_ref("u", uid))
                    except ApiError:
                        users[uid] = None
                if users[uid] is not None:
                    made += reminders.plan(conn, todo, users[uid], now)
        except Exception as e:  # noqa: BLE001
            log.error("할 일 알림 채우기 실패: todo=t_%s (%s)", todo["id"], _fail(e))
    return made
