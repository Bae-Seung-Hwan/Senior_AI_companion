"""어르신 본인의 공유 범위 조회·변경 (#41, GET/PATCH /senior/sharing, docs/screens/senior-sharing.md).

- 항목: share_schedule·share_health·share_mood(보호자 요약에 보일 칸)와 emergency_alert(긴급 알림 때 근거 발화)
- 기본값: 한 번도 정하지 않았으면 모두 꺼짐 (granted: false, decided_at: null)
- 변경은 consent_events에 grant/revoke를 한 줄씩 INSERT (이력). 지금 값과 같으면 줄을 남기지 않음
- 보호자는 바꿀 수 없음: 라우트에서 require_senior. DB도 share_*는 actor_id = user_id만 받음
- 읽는 쪽(profile·reports·guardian_reports·alerts)은 current_consents를 바로 읽으므로 끄면 즉시 안 보임
"""

from .errors import invalid
from .users import User

ITEMS = ("share_schedule", "share_health", "share_mood", "emergency_alert")


def _iso(at, user: User):
    return at.astimezone(user.tz).isoformat() if at else None


def current(conn, user: User) -> dict:
    rows = conn.execute(
        "SELECT consent_type, granted, decided_at FROM current_consents WHERE user_id = %s AND consent_type = ANY(%s)",
        (user.id, list(ITEMS)),
    ).fetchall()
    found = {r["consent_type"]: r for r in rows}
    return {"sharing": {
        item: {"granted": bool(found[item]["granted"]), "decided_at": _iso(found[item]["decided_at"], user)}
        if item in found else {"granted": False, "decided_at": None}
        for item in ITEMS
    }}


def update(conn, user: User, body: dict) -> dict:
    """body.sharing: {항목: true/false}. 일부만 보내도 됨. 모르는 항목·bool이 아닌 값은 400 (아무것도 안 바꿈)."""
    changes = body.get("sharing")
    if not isinstance(changes, dict) or not changes:
        raise invalid("sharing에 바꿀 항목을 {항목: true/false}로 보내 주세요")
    for item, on in changes.items():
        if item not in ITEMS:
            raise invalid(f"모르는 공유 항목입니다: {item}")
        if not isinstance(on, bool):
            raise invalid(f"{item}은 true나 false여야 합니다")
    with conn.transaction():
        # Serialize each senior's writes before reading the latest decisions.
        conn.execute("SELECT id FROM users WHERE id = %s FOR NO KEY UPDATE", (user.id,))
        now = current(conn, user)["sharing"]
        for item, on in changes.items():
            if now[item]["granted"] != on:
                conn.execute(
                    "INSERT INTO consent_events (user_id, consent_type, action, actor_id, channel, created_at)"
                    " VALUES (%s, %s, %s, %s, 'app', clock_timestamp())",
                    (user.id, item, "grant" if on else "revoke", user.id),
                )
        return current(conn, user)
