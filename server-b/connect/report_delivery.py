"""보호자별 하루 요약 예약, 주간 묶음 발송, 앱 공개 시점의 공유 범위."""

import logging
import re
from datetime import UTC, date, datetime, time, timedelta

from . import profile, reports
from .alerts import _senior_name, quiet_until
from .errors import invalid
from .expo_push import record_attempt, send_push
from .ids import to_ref
from .push import Push, Sender, SendResult
from .users import User, load_user

log = logging.getLogger(__name__)
DEFAULT_TIME = time(21)
SENIOR_FAILURES = 3  # 한 차례에 같은 어르신 준비가 이만큼 실패하면 그 차례엔 건너뜀
MAX_PREPARATION_FAILURES = 3
UNCONFIRMED = "SEND_UNCONFIRMED"


def lock_guardian(conn, guardian_id: int) -> None:
    conn.execute("SELECT id FROM users WHERE id = %s FOR NO KEY UPDATE", (guardian_id,))


def _time(conn, user_id: int, column: str) -> time | None:
    # column은 이 모듈의 두 고정 컬럼 중 하나.
    row = conn.execute(f"SELECT {column} FROM user_preferences WHERE user_id = %s", (user_id,)).fetchone()
    return row[column] if row else None


def preferences(conn, guardian: User) -> dict:
    receive_time = _time(conn, guardian.id, "guardian_report_receive_time")
    return {"report_receive_time": receive_time.strftime("%H:%M") if receive_time else None}


def save_preferences(conn, guardian: User, body: dict) -> dict:
    value = body.get("report_receive_time")
    if "report_receive_time" not in body or (value is not None and (
        not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value)
    )):
        raise invalid("report_receive_time은 HH:MM 또는 null이어야 합니다")
    receive_time = time.fromisoformat(value) if value is not None else None
    lock_guardian(conn, guardian.id)
    conn.execute(
        """INSERT INTO user_preferences (user_id, guardian_report_receive_time) VALUES (%s, %s)
           ON CONFLICT (user_id) DO UPDATE SET guardian_report_receive_time = EXCLUDED.guardian_report_receive_time,
                                               updated_at = now()""", (guardian.id, receive_time),
    )
    rows = conn.execute(
        """SELECT d.id, d.report_week, r.date, r.user_id
             FROM notification_deliveries d JOIN daily_reports r ON r.id = d.subject_id
             JOIN users s ON s.id = r.user_id AND s.deleted_at IS NULL
            WHERE d.subject_type = 'daily_report' AND d.kind = 'report'
              AND d.recipient_id = %s AND d.status = 'scheduled'""", (guardian.id,),
    ).fetchall()
    for row in rows:
        senior = load_user(conn, to_ref("u", row["user_id"]))
        due = _scheduled_at(conn, senior, guardian, row["report_week"] or row["date"], receive_time,
                            weekly=row["report_week"] is not None)
        conn.execute("UPDATE notification_deliveries SET scheduled_at = %s WHERE id = %s", (due, row["id"]))
    return {"report_receive_time": value}


def _scheduled_at(conn, senior: User, guardian: User, day: date, receive_time: time | None, *,
                  weekly: bool) -> datetime:
    base = _time(conn, senior.id, "report_send_time") or DEFAULT_TIME
    if weekly:
        base = max(DEFAULT_TIME, base)
    earliest = datetime.combine(day, base, senior.tz)
    if receive_time is None:
        return earliest
    guardian_day = earliest.astimezone(guardian.tz).date()
    chosen = datetime.combine(guardian_day, receive_time, guardian.tz)
    if chosen.astimezone(UTC) < earliest.astimezone(UTC):
        chosen = datetime.combine(guardian_day + timedelta(days=1), receive_time, guardian.tz)
    return chosen.astimezone(UTC)


def plan(conn, senior: User, guardian: User, day: date, now: datetime) -> tuple[datetime, date | None]:
    receive_time = _time(conn, guardian.id, "guardian_report_receive_time")
    if profile.current_plan(conn, senior.id, now) != "free":
        return _scheduled_at(conn, senior, guardian, day, receive_time, weekly=False), None

    current_day = max(day, now.astimezone(senior.tz).date())
    week = current_day + timedelta(days=6 - current_day.weekday())
    due = _scheduled_at(conn, senior, guardian, week, receive_time, weekly=True)
    previous_week = week - timedelta(days=7)
    if previous_week - timedelta(days=6) <= day <= previous_week:
        pending = conn.execute(
            f"""SELECT min(d.scheduled_at) FILTER (WHERE d.status = 'scheduled') AS due,
                       bool_or({reports.REPORT_PUBLISHED}) AS attempted
                 FROM notification_deliveries d JOIN daily_reports r ON r.id = d.subject_id
                WHERE d.subject_type = 'daily_report' AND d.kind = 'report' AND r.user_id = %s
                  AND d.recipient_id = %s AND d.report_week = %s""",
            (senior.id, guardian.id, previous_week),
        ).fetchone()
        # 지난주 묶음을 아직 공개하지 않았다면 예정 시각이 지났어도 다음 발송 차례에 보낸다.
        if not pending["attempted"]:
            return pending["due"] or _scheduled_at(
                conn, senior, guardian, previous_week, receive_time, weekly=True,
            ), previous_week
    attempted = conn.execute(
        f"""SELECT 1 FROM notification_deliveries d JOIN daily_reports r ON r.id = d.subject_id
            WHERE d.subject_type = 'daily_report' AND d.kind = 'report' AND r.user_id = %s
              AND d.recipient_id = %s AND d.report_week = %s AND ({reports.REPORT_PUBLISHED}) LIMIT 1""",
        (senior.id, guardian.id, week),
    ).fetchone()
    if attempted:
        week += timedelta(days=7)
        due = _scheduled_at(conn, senior, guardian, week, receive_time, weekly=True)
    return due, week


_DUE = """
  FROM notification_deliveries d JOIN daily_reports r ON r.id = d.subject_id
  JOIN users s ON s.id = r.user_id
 WHERE d.subject_type = 'daily_report' AND d.kind = 'report' AND d.channel = 'push'
   AND ((d.status IN ('queued', 'scheduled') AND d.scheduled_at <= %(now)s)
        OR (d.status = 'queued' AND d.scheduled_at IS NULL))
   AND NOT (d.id = ANY(%(bad)s::bigint[]))
"""


def _claim(conn, now: datetime, skip: list[int], bad: list[int], current: dict) -> tuple | None:
    # 한 어르신의 수신·묶음 준비를 직렬화. 보호자별 설정과는 보호자 행으로 순서를 맞춤.
    # bad: 이번 차례에 준비하다 오류가 난 줄. current: 지금 다루는 줄 (오류가 나면 run_due가 bad에 넣음)
    args = {"now": now, "skip": skip, "bad": bad}
    senior_row = conn.execute(
        f"SELECT s.id {_DUE} AND NOT (s.id = ANY(%(skip)s::bigint[]))"
        " ORDER BY d.scheduled_at NULLS FIRST, d.id LIMIT 1 FOR NO KEY UPDATE OF s SKIP LOCKED", args,
    ).fetchone()
    if senior_row is None:
        return None
    sid = senior_row["id"]
    skip.append(sid)
    row = conn.execute(
        f"SELECT d.id, d.recipient_id, d.report_week, r.date, s.deleted_at {_DUE}"
        " AND r.user_id = %(sid)s ORDER BY d.scheduled_at NULLS FIRST, d.id LIMIT 1", {**args, "sid": sid},
    ).fetchone()
    if row is None:
        return "deferred", 0
    current["id"] = row["id"]
    guardian_id = row["recipient_id"]
    lock_guardian(conn, guardian_id)
    # 설정이 바뀌는 동안 기다렸으면 바뀐 예정 시각을 다시 확인.
    due_row = conn.execute(f"SELECT d.scheduled_at {_DUE} AND d.id = %(id)s", {**args, "id": row["id"]}).fetchone()
    if due_row is None:
        return "deferred", 0

    linked = conn.execute(
        """SELECT 1 FROM guardian_links l JOIN users g ON g.id = l.guardian_id
            WHERE l.senior_id = %s AND l.guardian_id = %s AND l.status = 'active' AND g.deleted_at IS NULL""",
        (sid, guardian_id),
    ).fetchone()
    if row["deleted_at"] is not None or linked is None:
        conn.execute("UPDATE notification_deliveries SET status = 'canceled', error_code = 'UNLINKED' WHERE id = %s",
                     (row["id"],))
        return "dropped", 1

    guardian = load_user(conn, to_ref("u", guardian_id))
    if due_row["scheduled_at"] is None:  # #52 이전 DB의 대기 줄은 처음 처리할 때 예약
        current["senior_step"] = True
        senior = load_user(conn, to_ref("u", sid))
        current["senior_step"] = False
        due, week = plan(conn, senior, guardian, row["date"], now)
        if week is None and due < now:
            conn.execute(
                "UPDATE notification_deliveries SET status = 'canceled', error_code = 'LEGACY_REPORT_BACKLOG',"
                " report_shared_sections = %s WHERE id = %s",
                (sorted(reports.shared(conn, sid)), row["id"]),
            )
            return "dropped", 1

        conn.execute(
            "UPDATE notification_deliveries SET status = 'scheduled', scheduled_at = %s, report_week = %s WHERE id = %s",
            (due, week, row["id"]),
        )
        return "deferred", 1

    weekly = row["report_week"] is not None
    rows = conn.execute(
        f"""SELECT d.id, r.id AS report_id, r.brief {_DUE}
             AND r.user_id = %(sid)s AND d.recipient_id = %(guardian)s
             AND (d.id = %(id)s OR d.report_week = %(week)s)
             ORDER BY r.date, d.id FOR UPDATE OF d""",
        {**args, "sid": sid, "guardian": guardian_id, "id": row["id"], "week": row["report_week"]},
    ).fetchall()
    if not rows:
        return "deferred", 0
    ids = [r["id"] for r in rows]
    quiet = quiet_until(guardian, now)
    if quiet is not None:
        conn.execute("UPDATE notification_deliveries SET status = 'scheduled', scheduled_at = %s WHERE id = ANY(%s)",
                     (quiet, ids))
        return "deferred", len(ids)

    current["senior_step"] = True
    name = _senior_name(conn, sid)
    scope = sorted(reports.shared(conn, sid))
    current["senior_step"] = False
    tokens = tuple(r["token"] for r in conn.execute(
        "SELECT token FROM push_tokens WHERE user_id = %s AND revoked_at IS NULL ORDER BY id", (guardian_id,),
    ))
    data = {"type": "guardian_report", "senior_id": to_ref("u", sid)}
    if weekly:
        title = f"{name} 이번 주 요약"
        body = f"이번 주 요약 {len(rows)}개가 도착했어요. 기본 요금제부터 매일 받을 수 있어요."
        data["week_ending"] = row["report_week"].isoformat()
    else:
        title = f"{name} 하루 요약"
        body = rows[0]["brief"]
        data["report_id"] = to_ref("r", rows[0]["report_id"])
    # 외부 호출 전에 앱에서 볼 수 있게 함. 중간에 멈춰도 공유 범위는 보존하고 푸시는 재발송하지 않음.
    conn.execute(
        "UPDATE notification_deliveries SET status = 'failed', error_code = %s, report_shared_sections = %s"
        " WHERE id = ANY(%s)", (UNCONFIRMED, scope, ids),
    )
    return Push(guardian_id, tokens, title, body, data), ids, [r["report_id"] for r in rows]


def _send(conn, sender: Sender, push: Push) -> SendResult:
    if sender.needs_tokens and not push.tokens:
        return SendResult(False, "NO_PUSH_TOKEN")
    try:
        return send_push(conn, sender, push)
    except Exception as e:  # noqa: BLE001 - 예외에 요약 본문이 섞이지 않게 종류만 남김
        log.warning("요약 푸시 결과 확인 실패 (%s)", type(e).__name__)
        return SendResult(False, UNCONFIRMED)


def run_due(conn, sender: Sender, now: datetime, batch: int = 100) -> dict:
    counts = {"sent": 0, "failed": 0, "dropped": 0, "deferred": 0}
    skip: list[int] = []
    bad: list[int] = []
    failures: dict[int, int] = {}
    for _ in range(batch):
        if conn.broken:
            break
        previous_skips = len(skip)
        claim = None
        current: dict = {}
        try:
            with conn.transaction():
                claim = _claim(conn, now, skip, bad, current)
            if claim is None:
                break
            # 줄을 실제로 바꾼 어르신에게 예약 줄이 더 있으면 같은 차례에도 처리함.
            # 바꾼 것이 없으면(짧은 경합) 이번 차례엔 건너뜀: 같은 어르신을 빈 트랜잭션으로 계속 돌지 않게
            progressed = not isinstance(claim[0], str) or claim[1] > 0
            if len(skip) > previous_skips and progressed:
                skip.pop()
            if isinstance(claim[0], str):
                outcome, count = claim
                counts[outcome] += count
                continue
            push, ids, report_ids = claim
            result = _send(conn, sender, push)
            status = "sent" if result.ok else "failed"
            with conn.transaction():
                # 티켓 하나가 묶음 전체를 대표함: ticket_id가 기본키라 줄마다 남길 수 없어 첫 줄에 연결 (오류 코드는 ids 전체에 기록)
                record_attempt(conn, ids[0], result)
                conn.execute(
                    """UPDATE notification_deliveries SET status = %s, sent_at = %s, error_code = %s,
                               provider_message_id = %s WHERE id = ANY(%s)""",
                    (status, now if result.ok else None, result.error_code, result.provider_message_id, ids),
                )
                if result.ok:
                    conn.execute("UPDATE daily_reports SET sent_at = COALESCE(sent_at, %s) WHERE id = ANY(%s)",
                                 (now, report_ids))
            counts[status] += len(ids)
        except Exception as e:  # noqa: BLE001 - 한 수신자의 오류가 다른 발송을 막지 않게
            log.error("요약 발송 처리 실패 (%s)", type(e).__name__)
            if claim is None and "id" in current:
                bad.append(current["id"])
                if len(skip) > previous_skips:
                    sid = skip[-1]
                    if current.get("senior_step"):
                        failures[sid] = failures.get(sid, 0) + 1
                    if failures.get(sid, 0) < SENIOR_FAILURES:
                        skip.pop()
                with conn.transaction():
                    failed = conn.execute(
                        """UPDATE notification_deliveries
                              SET report_preparation_failures = report_preparation_failures + 1,
                                  status = CASE WHEN report_preparation_failures + 1 >= %s
                                                THEN 'failed' ELSE status END,
                                  error_code = 'REPORT_PREPARATION_FAILED'
                            WHERE id = %s AND status IN ('queued', 'scheduled')
                              AND (scheduled_at IS NULL OR scheduled_at <= %s)
                            RETURNING status""",
                        (MAX_PREPARATION_FAILURES, current["id"], now),
                    ).fetchone()
                if failed and failed["status"] == "failed":
                    counts["failed"] += 1
            elif claim is None and len(skip) == previous_skips:
                break
    return counts
