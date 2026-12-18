"""보호자 앱 하루 요약: G2 목록, G3 상세, 열어 봄 (#51, docs/screens/guardian.md G2·G3 "열어 본 기록").

- 보이는 요약: 연결된(active) 어르신의 요약 중 그 보호자에게 공개한 것. 푸시 성공 여부와 상관없이
  발송 시도부터 보이며, 이미 열었던 요약도 계속 볼 수 있음. 대기 중인 요약은 아직 안 보임.
- 공유 범위: 이 보호자에게 공개한 때 범위와 어르신의 지금 동의가 겹치는 항목.
- 상세(GET)는 아무것도 바꾸지 않고, 열어 본 기록은 `POST …/opened`로 따로 (G5 `alerts.guardian_opened`와 같은 이유:
  미리 불러오기·새로고침이 열어 본 것으로 세지지 않게)
"""

from datetime import datetime

from .alerts import _iso, _senior_name, tz_of
from .errors import ApiError
from .ids import from_ref, to_ref
from .reports import REPORT_AVAILABLE, SECTIONS, shared
from .users import User

# 그 보호자가 지금 연결된 뒤 받은 요약 (alerts._ACTIVE_ALERT_LINK와 같은 이유: 연결 전·끊긴 동안 것은 안 보임).
# 요약 자체가 아니라 발송 줄 시각을 봄: 연결 뒤 덮어쓴 요약은 새로 연결된 보호자에게도 발송 줄이 생김 (reports._queue)
_VISIBLE = f"""
  FROM daily_reports r
  JOIN guardian_links l ON l.senior_id = r.user_id AND l.guardian_id = %(g)s AND l.status = 'active'
 WHERE EXISTS (SELECT 1 FROM notification_deliveries d
                WHERE d.subject_type = 'daily_report' AND d.subject_id = r.id AND d.recipient_id = %(g)s
                  AND d.kind = 'report' AND d.created_at >= l.linked_at AND {REPORT_AVAILABLE})
"""


def _opened_at(conn, report_id: int, guardian_id: int) -> datetime | None:
    return conn.execute(
        "SELECT min(opened_at) AS at FROM notification_deliveries"
        " WHERE subject_type = 'daily_report' AND subject_id = %s AND recipient_id = %s",
        (report_id, guardian_id),
    ).fetchone()["at"]


def guardian_list(conn, guardian: User, senior_ref: str, limit: int = 60) -> dict:
    """G2. 날짜 + brief만 (기분·일정 미리보기 없음), 최근 날짜부터. 요약이 없는 날은 줄이 없음."""
    sid = from_ref("u", senior_ref)
    if sid is None:
        return {"reports": []}
    rows = conn.execute(
        f"SELECT r.id, r.user_id, r.date, r.brief {_VISIBLE} AND r.user_id = %(s)s ORDER BY r.date DESC LIMIT %(n)s",
        {"g": guardian.id, "s": sid, "n": limit},
    ).fetchall()
    tz = tz_of(conn, sid)
    return {"reports": [
        {"report_id": to_ref("r", r["id"]), "date": r["date"].isoformat(), "brief": r["brief"],
         "opened_at": _iso(_opened_at(conn, r["id"], guardian.id), tz)}
        for r in rows
    ]}


def _visible_report(conn, guardian: User, report_ref: str) -> dict:
    rid = from_ref("r", report_ref)
    row = None if rid is None else conn.execute(f"SELECT r.* {_VISIBLE} AND r.id = %(r)s",
                                                {"g": guardian.id, "r": rid}).fetchone()
    if row is None:
        # 남의 요약이나 아직 안 받은 요약이 있는지도 알려 주지 않음
        raise ApiError(404, "NOT_FOUND", "없는 report_id입니다")
    return row


def shared_with_guardian(conn, report_id: int, senior_id: int, guardian_id: int) -> set[str]:
    """공개한 때와 지금 범위의 교집합. 스냅샷 없는 옛 발송은 기본 요약만 표시."""
    rows = conn.execute(
        """SELECT report_shared_sections FROM notification_deliveries
            WHERE subject_type = 'daily_report' AND kind = 'report'
              AND subject_id = %s AND recipient_id = %s AND report_shared_sections IS NOT NULL""",
        (report_id, guardian_id),
    ).fetchall()
    sent = {section for row in rows for section in row["report_shared_sections"]}
    return sent & shared(conn, senior_id)


def has_pending_guardian(conn, report_id: int, guardian_ids: list[int]) -> bool:
    """발송을 기다리는 줄이 있고 아직 요약이 공개되지 않은 보호자가 있는지 확인."""
    return conn.execute(
        f"""SELECT 1 FROM notification_deliveries d
             WHERE d.subject_type = 'daily_report' AND d.kind = 'report'
               AND d.subject_id = %s AND d.recipient_id = ANY(%s)
             GROUP BY d.recipient_id
            HAVING bool_or(d.status IN ('queued', 'scheduled')) AND NOT bool_or({REPORT_AVAILABLE})
             LIMIT 1""",
        (report_id, guardian_ids),
    ).fetchone() is not None


def guardian_detail(conn, guardian: User, report_ref: str) -> dict:
    """G3. 공유한 항목만 (mock report_mock.guardian_view와 같은 규칙). 아무것도 바꾸지 않음."""
    r = _visible_report(conn, guardian, report_ref)
    visible_sections = shared_with_guardian(conn, r["id"], r["user_id"], guardian.id)
    stats = {}
    if "conversation_count" in r["stats"]:
        stats["conversation_count"] = r["stats"]["conversation_count"]  # 늘 (안부 확인용)
    if "schedule" in visible_sections and "completed_todos" in r["stats"]:
        stats["completed_todos"] = r["stats"]["completed_todos"]  # 할 일 수도 일정 정보
    return {
        "report_id": to_ref("r", r["id"]),
        "senior_id": to_ref("u", r["user_id"]),
        "senior_name": _senior_name(conn, r["user_id"]),
        "date": r["date"].isoformat(),
        "brief": r["brief"],  # 공유 범위와 상관없이 늘
        "sections": {n: r[f"section_{n}"] for n in SECTIONS
                     if n in visible_sections and (r[f"section_{n}"] or "").strip()},
        "stats": stats,
        "mood_level": r["mood_level"] if "mood" in visible_sections else None,
        "opened_at": _iso(_opened_at(conn, r["id"], guardian.id), tz_of(conn, r["user_id"])),
    }


def guardian_opened(conn, guardian: User, report_ref: str, now: datetime) -> dict:
    """보호자가 G3에서 요약을 봄. alerts.guardian_opened와 같은 순서: 그 보호자의 줄을 잠그고
    (1) 아직 안 보낸 줄을 취소 → (2) opened_at이 빈 줄에 지금 시각. 다시 불러도 처음 연 시각은 그대로."""
    r = _visible_report(conn, guardian, report_ref)
    args = {"r": r["id"], "g": guardian.id, "now": now}
    where = "subject_type = 'daily_report' AND subject_id = %(r)s AND recipient_id = %(g)s"
    conn.execute(f"SELECT id FROM notification_deliveries WHERE {where} FOR UPDATE", args)
    conn.execute(
        f"UPDATE notification_deliveries SET status = 'canceled' WHERE {where} AND status IN ('queued', 'scheduled')",
        args,
    )
    conn.execute(
        f"UPDATE notification_deliveries SET opened_at = %(now)s WHERE {where} AND opened_at IS NULL"
        "   AND status NOT IN ('queued', 'scheduled')",
        args,
    )
    tz = tz_of(conn, r["user_id"])
    return {"report_id": to_ref("r", r["id"]), "opened_at": _iso(_opened_at(conn, r["id"], guardian.id), tz)}
