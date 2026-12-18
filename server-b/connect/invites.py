"""보호자 초대·연결·해제 (#40). 표는 schema.sql의 guardian_invites·guardian_links를 그대로 씀 (마이그레이션 없음).

- POST /senior/guardian-invites: 어르신이 초대 코드를 만듦. 앱이 코드와 링크를 OS 공유 창(카톡 등)으로 보냄
- POST /guardian/invites/accept: 코드를 받은 사람이 수락. 아직 가입 전이면 여기서 보호자 계정을 만듦
- DELETE /senior/guardians/{guardian_id}: 어르신이 연결을 끊음. 보호자 API·알림 발송은 모두 활성 연결만 보므로
  (alerts·guardian_reports·report_delivery·notifier) 끊는 순간부터 요약·알림을 못 보고, 기다리던 발송도 취소됨

규칙
- 코드는 8자, 헷갈리는 글자(0·O·1·I·L) 없는 대문자·숫자. 한 번만 쓰고 INVITE_TTL 뒤 만료. 확인은 서버에서만
- 연결 대상은 초대 행의 senior_id뿐: 요청 본문에 어르신 id를 받지 않음 (다른 어르신에게 붙을 수 없게)
- 코드가 틀리거나 쓰였거나 만료됐으면 계정을 만들지 않음 (한 트랜잭션)
- 이미 연결된 보호자가 같은 어르신의 새 코드를 쓰면 409 ALREADY_LINKED, 코드는 쓰지 않은 채로 남음
"""

import re
import secrets
from datetime import datetime, timedelta

import psycopg

from . import guardians
from .alerts import tz_of
from .errors import ApiError, invalid
from .ids import from_ref, to_ref
from .senior_profile import text_field
from .users import User

INVITE_TTL = timedelta(hours=72)  # 정할 것: 초대 유효 기간 (PR 본문)
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 8
MAX_RELATION_LENGTH = 20


def _code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(value) -> str:
    """사람이 옮겨 적은 코드: 띄어쓰기·하이픈은 빼고 대문자로."""
    if not isinstance(value, str):
        raise invalid("code가 필요합니다")
    code = re.sub(r"[\s-]", "", value).upper()
    if not code:
        raise invalid("code가 필요합니다")
    return code


def normalize_phone(value) -> str | None:
    """보호자 번호 → E.164. 010-1234-5678처럼 0으로 시작하면 한국 번호로 봄. 비우면 null."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise invalid("phone은 글자여야 합니다")
    phone = re.sub(r"[\s()-]", "", value)
    if not phone:
        return None
    if re.fullmatch(r"0[0-9]{8,10}", phone):
        phone = "+82" + phone[1:]
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
        raise invalid("phone은 휴대폰 번호여야 합니다 (예: 010-1234-5678)")
    return phone


def create(conn, senior: User, body: dict, now: datetime) -> dict:
    relation = body.get("relation")
    if relation is not None and not isinstance(relation, str):
        raise invalid("relation은 글자여야 합니다")
    relation = (relation or "").strip() or None
    if relation and len(relation) > MAX_RELATION_LENGTH:
        raise invalid(f"relation은 {MAX_RELATION_LENGTH}자 이하여야 합니다")
    expires_at = now + INVITE_TTL
    for _ in range(5):  # 31^8 중 겹칠 일은 거의 없지만 UNIQUE에 걸리면 다시 뽑음
        try:
            with conn.transaction():
                row = conn.execute(
                    """INSERT INTO guardian_invites (senior_id, code, relation, expires_at, created_at)
                       VALUES (%s, %s, %s, %s, %s) RETURNING id, code""",
                    (senior.id, _code(), relation, expires_at, now),
                ).fetchone()
            break
        except psycopg.errors.UniqueViolation:
            continue
    else:
        raise ApiError(503, "INVITE_UNAVAILABLE", "초대 코드를 만들지 못했습니다. 잠시 뒤 다시 해 주세요")
    return {"invite_id": to_ref("gi", row["id"]), "code": row["code"], "relation": relation,
            "expires_at": expires_at.astimezone(senior.tz).isoformat()}


def _guardian_fields(body: dict) -> dict:
    return {
        "name": text_field(body.get("name"), "name", required=True),
        "display_name": text_field(body.get("display_name"), "display_name"),
        "phone": normalize_phone(body.get("phone")),
    }


def accept(conn, subject: str | None, user_id: str | None, body: dict, now: datetime) -> dict:
    """수락하는 사람: 토큰이 있으면 그 계정(없으면 새로 만듦), dev에서 토큰 없이 user_id가 있으면 그 계정,
    둘 다 없으면(dev) 새 보호자 계정."""
    code = normalize_code(body.get("code"))
    with conn.transaction():
        invite = conn.execute(
            """SELECT i.id, i.senior_id, i.relation, i.expires_at, i.used_at, s.deleted_at
                 FROM guardian_invites i JOIN users s ON s.id = i.senior_id
                WHERE i.code = %s FOR UPDATE OF i""",
            (code,),
        ).fetchone()
        if invite is None or invite["deleted_at"] is not None:
            raise ApiError(404, "INVITE_NOT_FOUND", "없는 초대 코드입니다")
        if invite["used_at"] is not None:
            raise ApiError(409, "INVITE_USED", "이미 쓴 초대 코드입니다. 어르신께 새 코드를 받아 주세요")
        if invite["expires_at"] <= now:
            raise ApiError(410, "INVITE_EXPIRED", "기간이 지난 초대 코드입니다. 어르신께 새 코드를 받아 주세요")

        guardian_id = _guardian(conn, subject, user_id, body, now)
        try:
            with conn.transaction():
                link = conn.execute(
                    """INSERT INTO guardian_links (senior_id, guardian_id, relation, invite_id, linked_at)
                       VALUES (%s, %s, %s, %s, %s) RETURNING linked_at""",
                    (invite["senior_id"], guardian_id, invite["relation"], invite["id"], now),
                ).fetchone()
        except psycopg.errors.UniqueViolation:
            raise ApiError(409, "ALREADY_LINKED", "이미 연결된 어르신입니다") from None
        conn.execute(
            "UPDATE guardian_invites SET used_by = %s, used_at = %s, invitee_phone = NULL WHERE id = %s",
            (guardian_id, now, invite["id"]),
        )
    senior = conn.execute("SELECT name, display_name FROM users WHERE id = %s", (invite["senior_id"],)).fetchone()
    linked_at = link["linked_at"].astimezone(tz_of(conn, invite["senior_id"]))  # expires_at처럼 어르신 시간대
    return {"guardian_id": to_ref("u", guardian_id), "senior_id": to_ref("u", invite["senior_id"]),
            # 보호자 앱 G1과 같은 호칭 규칙 (guardians.for_guardian)
            "senior_name": guardians.optional_text(senior["display_name"]) or guardians.honorific(senior["name"]),
            "relation": invite["relation"], "linked_at": linked_at.isoformat()}


def _guardian(conn, subject: str | None, user_id: str | None, body: dict, now: datetime) -> int:
    if subject is not None:
        row = conn.execute(
            "SELECT user_id FROM auth_identities WHERE provider = 'supabase' AND provider_uid = %s", (subject,),
        ).fetchone()
        uid = row["user_id"] if row else None
    else:
        uid = from_ref("u", user_id) if user_id else None
        if user_id and uid is None:
            raise ApiError(404, "USER_NOT_FOUND", "사용자를 찾을 수 없습니다")
    if uid is not None:
        user = conn.execute("SELECT role FROM users WHERE id = %s AND deleted_at IS NULL", (uid,)).fetchone()
        if user is None:
            raise ApiError(404, "USER_NOT_FOUND", "사용자를 찾을 수 없습니다")
        if user["role"] != "guardian":
            raise ApiError(403, "NOT_GUARDIAN", "어르신 계정으로는 보호자 초대를 받을 수 없습니다")
        return uid
    f = _guardian_fields(body)
    uid = conn.execute(
        """INSERT INTO users (role, name, display_name, phone, created_at)
           VALUES ('guardian', %(name)s, %(display_name)s, %(phone)s, %(now)s) RETURNING id""",
        {**f, "now": now},
    ).fetchone()["id"]
    if subject is not None:
        try:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO auth_identities (user_id, provider, provider_uid) VALUES (%s, 'supabase', %s)",
                    (uid, subject),
                )
        except psycopg.errors.UniqueViolation:
            raise ApiError(409, "ALREADY_SIGNED_UP", "이미 가입한 계정입니다") from None
    return uid


def disconnect(conn, senior: User, guardian_ref: str, now: datetime) -> dict:
    guardian_id = from_ref("u", guardian_ref)
    row = guardian_id and conn.execute(
        """UPDATE guardian_links SET status = 'revoked', revoked_at = %s, revoked_by = %s
            WHERE senior_id = %s AND guardian_id = %s AND status = 'active' RETURNING id""",
        (now, senior.id, senior.id, guardian_id),
    ).fetchone()
    if not row:
        raise ApiError(404, "NOT_FOUND", "연결된 보호자가 아닙니다")
    return guardians.for_senior(conn, senior)
