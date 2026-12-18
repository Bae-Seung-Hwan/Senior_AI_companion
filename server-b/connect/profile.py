"""사용자·공유 범위 조회 (명세 7, GET /users/{user_id}).

mock(tools/mocks/user_mock.py)과 같은 모양. 꼭 필요한 필드만 (실명·전화번호·생년·행정동·주소는 넣지 않음).

- area_name: users.region_code → regions.name ("서울 강남구 역삼1동")에서 **마지막 행정동을 뗀 시·구까지**.
  regions.code는 늘 행정동 코드라 마지막 마디는 늘 행정동 ("세종 한솔동" → "세종")
- plan: 살아 있는 구독(trial·active·grace)의 등급, 없으면 free. trial은 trial_ends_at, active는 current_period_end가
  지났으면 끝난 것으로 봄 (칸이 비었으면 안 끝남) (status를 expired로 바꾸는 웹훅 #60 전에도 무료로). grace는 스토어가 결제를 다시 해 보는 동안이라
  기간이 지나도 유료
- sharing: consent_events의 share_* 최신 값. 한 번도 정하지 않았으면 granted: false, decided_at: null
- preferences: user_preferences (행이 없으면 schema.sql 기본값)
- updated_at: 이 응답에 담긴 것들(설정·공유 범위·연결·보호자 탈퇴·구독·호칭·지역)이 마지막으로 바뀐 시각.
  호칭·지역은 어르신 프로필 수정(#39 PUT /senior/profile)이 남기는 users.profile_updated_at으로 봄.
  시간대(timezone)는 바꾸는 API가 없어서 가입 시각까지만 봄
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from .ids import to_ref
from .users import DEFAULT_QUIET, User

SECTIONS = ("schedule", "health", "mood")
LIVE_STATUSES = ("trial", "active", "grace")  # schema.sql subscriptions_one_live와 같음
DEFAULT_REPORT_TIME = "21:00"
DEFAULT_TTS_SPEED = 1.0


def _iso(at: datetime | None, tz: ZoneInfo) -> str | None:
    return at.astimezone(tz).replace(microsecond=0).isoformat() if at else None


def _hm(t) -> str:
    return t.strftime("%H:%M")


def area_name(region_name: str | None) -> str | None:
    """날씨용 시·구. 두 마디 이상이면 마지막(행정동)을 뗌.

    "서울 강남구 역삼1동" → "서울 강남구", "경기 성남시 분당구 정자1동" → "경기 성남시 분당구",
    "세종 한솔동" → "세종". 한 마디면 그대로.
    """
    parts = (region_name or "").split()
    if not parts:
        return None
    return " ".join(parts[:-1] if len(parts) >= 2 else parts)


def current_plan(conn, user_id: int, now: datetime) -> str:
    row = conn.execute(
        """
        SELECT plan FROM subscriptions
         WHERE user_id = %s AND status = ANY(%s)
           AND (status <> 'trial' OR trial_ends_at IS NULL OR trial_ends_at > %s)
           AND (status <> 'active' OR current_period_end IS NULL OR current_period_end > %s)
         ORDER BY id DESC LIMIT 1
        """,
        (user_id, list(LIVE_STATUSES), now, now),
    ).fetchone()
    return row["plan"] if row else "free"


def get(conn, user: User, now: datetime) -> dict:
    tz = user.tz
    row = conn.execute(
        """
        SELECT u.display_name, u.timezone, u.created_at, u.profile_updated_at, r.name AS region_name,
               p.user_id IS NOT NULL AS has_prefs, p.quiet_start, p.quiet_end, p.report_send_time, p.tts_speed,
               p.updated_at AS prefs_updated_at
          FROM users u
          LEFT JOIN regions r ON r.code = u.region_code
          LEFT JOIN user_preferences p ON p.user_id = u.id
         WHERE u.id = %s
        """,
        (user.id,),
    ).fetchone()
    changed = [row["created_at"], row["profile_updated_at"], row["prefs_updated_at"]]

    if row["has_prefs"]:
        quiet = (row["quiet_start"], row["quiet_end"])
    else:
        quiet = DEFAULT_QUIET
    quiet_hours = {"start": _hm(quiet[0]), "end": _hm(quiet[1])} if quiet[0] is not None else None

    sub = conn.execute(
        "SELECT max(updated_at) AS at FROM subscriptions WHERE user_id = %s", (user.id,)
    ).fetchone()
    changed.append(sub["at"])

    out = {
        "user_id": user.ref,
        "role": user.role,
        "display_name": row["display_name"],
        "timezone": row["timezone"],
        "area_name": None,
        "plan": current_plan(conn, user.id, now),
        "guardians": [],
        "sharing": None,
        "preferences": {"quiet_hours": quiet_hours},
    }

    if user.role == "senior":
        out["area_name"] = area_name(row["region_name"])
        out["guardians"], links_at = _guardians(conn, user.id, tz)
        out["sharing"], consents_at = _sharing(conn, user.id, tz)
        changed += [links_at, consents_at]
        out["preferences"] = {
            "time_hints": {name: _hm(at) for name, at in user.hint_times.items()},
            "quiet_hours": quiet_hours,
            "tts_speed": float(row["tts_speed"]) if row["tts_speed"] is not None else DEFAULT_TTS_SPEED,
            "report_send_time": _hm(row["report_send_time"]) if row["report_send_time"] else DEFAULT_REPORT_TIME,
        }

    out["updated_at"] = _iso(max(at for at in changed if at is not None), tz)
    return out


def _guardians(conn, senior_id: int, tz: ZoneInfo) -> tuple[list[dict], datetime | None]:
    """연결된(해제되지 않은) 보호자. 탈퇴한 보호자는 뺌. 해제한 연결과 보호자 탈퇴도 바뀐 시각에는 셈."""
    rows = conn.execute(
        """
        SELECT l.guardian_id, l.relation, l.linked_at
          FROM guardian_links l
          JOIN users g ON g.id = l.guardian_id AND g.deleted_at IS NULL
         WHERE l.senior_id = %s AND l.status = 'active'
         ORDER BY l.linked_at, l.id
        """,
        (senior_id,),
    ).fetchall()
    last = conn.execute(
        """
        SELECT max(greatest(l.linked_at, l.revoked_at, g.deleted_at)) AS at
          FROM guardian_links l
          JOIN users g ON g.id = l.guardian_id
         WHERE l.senior_id = %s
        """,
        (senior_id,),
    ).fetchone()["at"]
    return [{"guardian_id": to_ref("u", r["guardian_id"]), "relation": r["relation"],
             "linked_at": _iso(r["linked_at"], tz)} for r in rows], last


def _sharing(conn, senior_id: int, tz: ZoneInfo) -> tuple[dict, datetime | None]:
    rows = conn.execute(
        """
        SELECT consent_type, granted, decided_at FROM current_consents
         WHERE user_id = %s AND consent_type = ANY(%s)
        """,
        (senior_id, [f"share_{s}" for s in SECTIONS]),
    ).fetchall()
    found = {r["consent_type"].removeprefix("share_"): r for r in rows}
    sharing = {s: {"granted": bool(found[s]["granted"]), "decided_at": _iso(found[s]["decided_at"], tz)}
               if s in found else {"granted": False, "decided_at": None} for s in SECTIONS}
    last = max((r["decided_at"] for r in rows), default=None)
    return sharing, last
