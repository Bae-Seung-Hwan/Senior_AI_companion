"""하루 요약 수신 (명세 3, #48). A가 매일 요약 배치를 돌린 뒤 어르신마다 한 번 부름.

- `POST /guardian-reports/daily`: 요약을 저장하고 연결된 보호자마다 발송 예정 시각을 기록함
- 사용자·날짜당 요약 하나. 보호자에게 공개하기 전에는 같은 날짜로 다시 올 때 덮어씀. 공개 후에는 409 ALREADY_SENT
- `generated_at`이 저장된 요약보다 이르면 덮어쓰지 않고 지금 요약으로 202 (늦게 도착한 옛 판, 같으면 덮어씀)
- 받은 `request_id`는 덮어쓴 뒤에도 모두 기억함(daily_report_requests). 예전 request_id로 재시도가 오면 새로 처리하지
  않고 지금 저장된 결과를 202로 돌려줌 (mock tools/mocks/report_mock.py와 같음)

**공유 범위 필터는 B가 함** (명세 3). A는 항목을 전부 보내고, `shared_sections`는 어르신이 지금 공유에 동의한(최신
share_* 동의) section. 내용은 보지 않음: section이 비어도 기분 동의면 `mood_level`, 일정 동의면 `completed_todos`가
보호자에게 감. 한 번도 정하지 않은 항목은 공유하지 않음. 응답을 만들 때마다 지금 동의로 셈해서, 재시도 사이에 동의를
바꿨으면 바뀐 값이 나감.

발송은 알림 스레드에서 처리함 (#52).
"""

import re
import uuid
from datetime import date, datetime

from psycopg.types.json import Jsonb

from . import report_delivery
from .alerts import _guardians, _iso
from .errors import ApiError, invalid
from .ids import to_ref
from .users import User

SECTIONS = ("schedule", "health", "mood")
MOOD_LEVELS = ("good", "normal", "low")
STATS = ("conversation_count", "completed_todos")


def require_senior(user: User) -> User:
    if user.role != "senior":
        raise ApiError(403, "NOT_SENIOR", "어르신 계정만 하루 요약을 받을 수 있습니다")
    return user


# ─── 검사 ────────────────────────────────


def _request_id(value) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise invalid("request_id는 UUID여야 합니다") from None


def _date(value) -> date:
    # fromisoformat은 20261202, 2026-W49-3도 받아서 형식부터 봄 (todos.py와 같게)
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise invalid("date는 YYYY-MM-DD 형식이어야 합니다")
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise invalid("date는 YYYY-MM-DD 형식이어야 합니다") from None


def _aware(value, field) -> datetime:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise invalid(f"{field}는 시간대가 있는 ISO 8601 시각이어야 합니다") from None
    if at.tzinfo is None:
        raise invalid(f"{field}에 시간대가 필요합니다")
    return at


def _validate(body: dict) -> dict:
    brief = body.get("brief")
    if not isinstance(brief, str) or not brief.strip():
        raise invalid("brief가 필요합니다")
    sections = body.get("sections")
    if sections is None:
        sections = {}
    if not isinstance(sections, dict):
        raise invalid("sections는 객체여야 합니다")
    for name in SECTIONS:
        if sections.get(name) is not None and not isinstance(sections[name], str):
            raise invalid(f"sections.{name}는 문자열 또는 null이어야 합니다")
    mood_level = body.get("mood_level")
    if mood_level not in MOOD_LEVELS:
        raise invalid("mood_level은 good / normal / low 중 하나여야 합니다")
    stats = body.get("stats")
    if stats is None:
        stats = {}
    if not isinstance(stats, dict):
        raise invalid("stats는 객체여야 합니다")
    for name in STATS:
        n = stats.get(name)
        if n is not None and (not isinstance(n, int) or isinstance(n, bool) or n < 0):
            raise invalid(f"stats.{name}는 0 이상의 정수여야 합니다")
    return {
        "date": _date(body.get("date")),
        "brief": brief.strip(),
        **{f"section_{n}": sections.get(n) for n in SECTIONS},
        "mood_level": mood_level,
        "stats": Jsonb({n: stats[n] for n in STATS if stats.get(n) is not None}),
        "generated_at": _aware(body.get("generated_at"), "generated_at"),
    }


# ─── 받기 ────────────────────────────────


def submit(conn, senior: User, body: dict, now: datetime) -> tuple[int, dict]:
    """POST /guardian-reports/daily. 202 + {report_id, shared_sections, deliveries}."""
    rid = _request_id(body.get("request_id"))
    seen = _report_of_request(conn, rid)
    if seen is not None:
        return _same_request(conn, seen, senior)
    v = _validate(body)
    try:
        # savepoint: request_id가 겹치면 덮어쓴 것까지 되돌림. 같은 request_id 재전송이 요약 줄 잠금을 기다리는 사이
        # 첫 요청이 커밋되고 더 새 요약이 덮어썼으면, 재전송이 옛 내용을 다시 쓰면 안 됨 (#110 A 리뷰)
        with conn.transaction():
            # 요약 발송 스레드와 같은 어르신 행을 잠가 발송 중에는 원본이 바뀌지 않게 함.
            conn.execute("SELECT id FROM users WHERE id = %s FOR NO KEY UPDATE", (senior.id,))
            seen = _report_of_request(conn, rid)
            if seen is not None:
                return _same_request(conn, seen, senior)
            report_id, written = _upsert(conn, senior, v)
            inserted = conn.execute(
                "INSERT INTO daily_report_requests (request_id, report_id) VALUES (%s, %s) ON CONFLICT DO NOTHING"
                " RETURNING request_id",
                (rid, report_id),
            ).fetchone()
            if inserted is None:  # 같은 request_id를 다른 요청이 먼저 넣음
                raise _SameRequest
    except _SameRequest:
        return _same_request(conn, _report_of_request(conn, rid), senior)
    if written:
        _queue(conn, report_id, senior, v["date"], now)
    return 202, _response(conn, report_id, senior)


class _SameRequest(Exception):
    pass


# 보호자 앱 공개와 요약 원본 확정에 함께 적용. 실패한 기존 발송은 스냅샷 없이 기본 요약만 공개.
REPORT_PUBLISHED = (
    "d.report_shared_sections IS NOT NULL OR "
    "(d.status IN ('sent', 'failed') AND d.error_code IS DISTINCT FROM 'REPORT_PREPARATION_FAILED')"
)
REPORT_AVAILABLE = f"({REPORT_PUBLISHED} OR d.opened_at IS NOT NULL)"


def _upsert(conn, senior: User, v: dict) -> tuple[int, bool]:
    """(요약 id, 덮어썼는지). 같은 날짜가 동시에 와도 한 줄만 생기게 upsert.

    이미 공개한 요약은 409. 저장된 것보다 generated_at이 이른 요약(늦게 도착한 옛 판)은 덮어쓰지 않음.
    WHERE에 걸려도 ON CONFLICT가 줄을 잠그므로 뒤의 SELECT는 그대로 믿을 수 있음.
    """
    published = conn.execute(
        "SELECT 1 FROM daily_reports r JOIN notification_deliveries d ON d.subject_id = r.id"
        " WHERE r.user_id = %s AND r.date = %s AND d.subject_type = 'daily_report'"
        f" AND d.kind = 'report' AND ({REPORT_PUBLISHED}) LIMIT 1", (senior.id, v["date"]),
    ).fetchone()
    if published:
        raise ApiError(409, "ALREADY_SENT", "이미 보호자 앱에 공개한 요약입니다")
    row = conn.execute(
        """
        INSERT INTO daily_reports (user_id, date, brief, section_schedule, section_health, section_mood, mood_level,
                                   stats, generated_at)
        VALUES (%(user_id)s, %(date)s, %(brief)s, %(section_schedule)s, %(section_health)s, %(section_mood)s,
                %(mood_level)s, %(stats)s, %(generated_at)s)
        ON CONFLICT (user_id, date) DO UPDATE
           SET brief = EXCLUDED.brief, section_schedule = EXCLUDED.section_schedule,
               section_health = EXCLUDED.section_health, section_mood = EXCLUDED.section_mood,
               mood_level = EXCLUDED.mood_level, stats = EXCLUDED.stats, generated_at = EXCLUDED.generated_at,
               updated_at = now()
         WHERE daily_reports.sent_at IS NULL AND daily_reports.generated_at <= EXCLUDED.generated_at
        RETURNING id
        """,
        {**v, "user_id": senior.id},
    ).fetchone()
    if row is not None:
        return row["id"], True
    kept = conn.execute(
        "SELECT id, sent_at FROM daily_reports WHERE user_id = %s AND date = %s", (senior.id, v["date"])
    ).fetchone()
    if kept["sent_at"] is not None:
        raise ApiError(409, "ALREADY_SENT", "이미 보호자에게 발송한 요약입니다")
    return kept["id"], False


def _report_of_request(conn, rid: str) -> dict | None:
    return conn.execute(
        "SELECT r.id, r.user_id FROM daily_report_requests q JOIN daily_reports r ON r.id = q.report_id"
        " WHERE q.request_id = %s",
        (rid,),
    ).fetchone()


def _same_request(conn, seen: dict, senior: User) -> tuple[int, dict]:
    if seen["user_id"] != senior.id:
        # 남의 요약을 돌려주지 않음. A의 재시도 버그일 가능성이 큼 (명세 1·4와 같은 규칙)
        raise invalid("request_id가 이미 다른 사용자의 요약에 쓰였습니다")
    return 202, _response(conn, seen["id"], senior)


def _queue(conn, report_id: int, senior: User, day: date, now: datetime) -> None:
    """연결된 보호자마다 발송 줄 하나. 덮어쓸 때는 이미 줄이 있는 보호자에게 더 만들지 않음 (그 사이 새로 연결된
    보호자만 더함). 발송 줄은 지우지 않으므로 그 사이 연결이 끊긴 보호자의 줄은 남고, 응답에서 빼고 보낼 때(#52) 거름.

    보호자가 보내기 전에 앱에서 미리 열어 봐서 `canceled`가 된 줄도 덮어쓸 때 다시 예약하지 않음.
    그 보호자는 그날 요약을 이미 봤고, 앱은 열 때마다 지금 저장된 요약을 보여 줌. 고칠 때마다 푸시가 또 가지 않게."""
    guardians = _guardians(conn, senior.id)
    for guardian_id in sorted(g.id for g in guardians):
        report_delivery.lock_guardian(conn, guardian_id)
    for g in guardians:
        due, week = report_delivery.plan(conn, senior, g, day, now)
        conn.execute(
            """
            INSERT INTO notification_deliveries (recipient_id, channel, subject_type, subject_id, kind, priority,
                                                 status, scheduled_at, report_week)
            SELECT %(g)s, 'push', 'daily_report', %(r)s, 'report', 'normal', 'scheduled', %(due)s, %(week)s
             WHERE NOT EXISTS (SELECT 1 FROM notification_deliveries
                                WHERE subject_type = 'daily_report' AND subject_id = %(r)s AND recipient_id = %(g)s
                                  AND error_code IS DISTINCT FROM 'UNLINKED')
            """,
            {"g": g.id, "r": report_id, "due": due, "week": week},
        )


# ─── 응답 ────────────────────────────────


def shared(conn, senior_id: int) -> set[str]:
    """어르신이 지금 공유에 동의한 section (최신 share_* 동의가 grant)."""
    rows = conn.execute(
        "SELECT consent_type FROM current_consents WHERE user_id = %s AND consent_type = ANY(%s) AND granted",
        (senior_id, [f"share_{s}" for s in SECTIONS]),
    ).fetchall()
    return {r["consent_type"].removeprefix("share_") for r in rows}


def _response(conn, report_id: int, senior: User) -> dict:
    granted = shared(conn, senior.id)
    # 그 사이 연결이 끊긴 보호자의 줄은 남아 있지만 보내지 않으므로 A에게 알리지 않음 (#110 A 리뷰)
    linked = [g.id for g in _guardians(conn, senior.id)]
    deliveries = conn.execute(
        "SELECT recipient_id, channel, kind, priority, status, scheduled_at, error_code FROM notification_deliveries"
        " WHERE subject_type = 'daily_report' AND subject_id = %s AND recipient_id = ANY(%s) ORDER BY id",
        (report_id, linked),
    ).fetchall()
    return {
        "report_id": to_ref("r", report_id),
        "shared_sections": [n for n in SECTIONS if n in granted],
        "deliveries": [
            {"guardian_id": to_ref("u", d["recipient_id"]), "channel": d["channel"], "kind": d["kind"],
             "priority": d["priority"], "status": d["status"], "scheduled_at": _iso(d["scheduled_at"], senior.tz),
             **({"push_result": "unconfirmed"} if d["error_code"] == report_delivery.UNCONFIRMED else {})}
            for d in deliveries
        ],
    }
