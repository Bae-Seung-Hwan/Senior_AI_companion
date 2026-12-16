"""어르신 앱 하루 요약 목록·상세 (#121, R2·R1)."""

from datetime import date

from . import guardian_reports, guardians, reports
from .errors import ApiError
from .ids import from_ref, to_ref
from .users import User


def _summary(row: dict) -> dict:
    return {"report_id": to_ref("r", row["id"]), "date": row["date"].isoformat(), "brief": row["brief"]}


def senior_list(conn, senior: User, *, limit: int, before: date | None) -> dict:
    rows = conn.execute(
        "SELECT id, date, brief FROM daily_reports"
        " WHERE user_id = %s AND date < COALESCE(%s::date, 'infinity'::date)"
        " ORDER BY date DESC LIMIT %s",
        (senior.id, before, limit + 1),
    ).fetchall()
    result = {"reports": [_summary(row) for row in rows[:limit]]}
    if len(rows) > limit:
        result["next_before"] = rows[limit - 1]["date"].isoformat()
    return result


def senior_detail(conn, senior: User, report_ref: str) -> dict:
    report_id = from_ref("r", report_ref)
    row = conn.execute(
        "SELECT * FROM daily_reports WHERE id = %s AND user_id = %s", (report_id, senior.id),
    ).fetchone() if report_id is not None else None
    if row is None:
        raise ApiError(404, "NOT_FOUND", "없는 report_id입니다")

    links = guardians.senior_links(conn, senior.id)
    shared = label = None
    if links:
        label = "가족" if len(links) > 1 else links[0]["relation"] or links[0]["display_name"] or "보호자"
        shared = _sharing(conn, row["id"], senior.id, [link["guardian_id"] for link in links])

    return {
        **_summary(row),
        "sections": {n: row[f"section_{n}"] for n in reports.SECTIONS if (row[f"section_{n}"] or "").strip()},
        "completed_todos": row["stats"].get("completed_todos"),
        "shared": shared,
        "guardian_label": label,
    }


def _sharing(conn, report_id: int, senior_id: int, guardian_ids: list[int]) -> dict[str, str]:
    # 가족 중 한 명이라도 앱에서 볼 수 있는 칸은 푸시 결과와 관계없이 공유로 표시함.
    delivered = set()
    for guardian_id in guardian_ids:
        delivered.update(guardian_reports.shared_with_guardian(conn, report_id, senior_id, guardian_id))
    has_pending = guardian_reports.has_pending_guardian(conn, report_id, guardian_ids)
    pending = reports.shared(conn, senior_id) if has_pending else set()
    return {n: "delivered" if n in delivered else "pending" if n in pending else "private" for n in reports.SECTIONS}
