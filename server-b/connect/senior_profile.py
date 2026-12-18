"""어르신 가입·프로필 (#39). 앱 API라 본인만 봅니다 (보호자·A에는 명세 7이 필요한 칸만 줌).

- POST /senior/signup: 어르신 계정을 만듦. 토큰이 있으면 그 sub를 auth_identities(provider 'supabase')로 이음.
  토큰 없이는 CONNECT_ENV=dev에서만 됨 (main.app_subject). 이미 이은 sub면 409 ALREADY_SIGNED_UP
- GET·PUT /senior/profile: 이름(실명, 필수)·호칭·생년·동네. PUT은 네 칸을 통째로 바꿈 (안 보낸 칸은 null)
- GET /regions?q=: 동네(행정동) 이름으로 찾기. 프로필의 region_code는 여기서 고른 값
"""

from datetime import datetime

import psycopg

from .errors import ApiError, invalid
from .ids import to_ref
from .users import User

MAX_NAME_LENGTH = 20
MIN_BIRTH_YEAR = 1900
MAX_REGION_QUERY = 20
MAX_REGIONS = 20


def text_field(value, field: str, *, required: bool = False, default_call: str | None = None) -> str | None:
    if value is not None and not isinstance(value, str):
        raise invalid(f"{field}는 글자여야 합니다")
    value = (value or "").strip()
    if not value:
        if required:
            raise invalid(f"{field}가 필요합니다")
        return None
    if len(value) > MAX_NAME_LENGTH and value != default_call:
        raise invalid(f"{field}는 {MAX_NAME_LENGTH}자 이하여야 합니다")
    return value


def _fields(conn, body: dict, now: datetime) -> dict:
    birth_year = body.get("birth_year")
    # bool은 int의 하위형이라 따로 막음
    if birth_year is not None and (type(birth_year) is not int or not MIN_BIRTH_YEAR <= birth_year <= now.year):
        raise invalid(f"birth_year는 {MIN_BIRTH_YEAR}~{now.year} 사이의 숫자여야 합니다")
    region_code = body.get("region_code")
    if region_code is not None and (
        not isinstance(region_code, str)
        or conn.execute("SELECT 1 FROM regions WHERE code = %s", (region_code,)).fetchone() is None
    ):
        raise invalid("없는 동네입니다. /regions에서 고른 region_code를 보내 주세요")
    name = text_field(body.get("name"), "name", required=True)
    return {
        "name": name,
        "display_name": text_field(body.get("display_name"), "display_name", default_call=f"{name} 님"),
        "birth_year": birth_year,
        "region_code": region_code,
    }


def get(conn, uid: int) -> dict:
    row = conn.execute(
        """
        SELECT u.name, u.display_name, u.birth_year, u.region_code, r.name AS region_name
          FROM users u LEFT JOIN regions r ON r.code = u.region_code
         WHERE u.id = %s
        """,
        (uid,),
    ).fetchone()
    return {"user_id": to_ref("u", uid), **row}


def signup(conn, subject: str | None, body: dict, now: datetime) -> dict:
    f = _fields(conn, body, now)
    try:
        with conn.transaction():
            uid = conn.execute(
                """
                INSERT INTO users (role, name, display_name, birth_year, region_code)
                VALUES ('senior', %(name)s, %(display_name)s, %(birth_year)s, %(region_code)s) RETURNING id
                """,
                f,
            ).fetchone()["id"]
            if subject is not None:
                conn.execute(
                    "INSERT INTO auth_identities (user_id, provider, provider_uid) VALUES (%s, 'supabase', %s)",
                    (uid, subject),
                )
    except psycopg.errors.UniqueViolation:
        # 같은 로그인으로 두 번 (동시에 눌러도). 위 users 행도 같이 되돌아감
        raise ApiError(409, "ALREADY_SIGNED_UP", "이미 가입한 계정입니다") from None
    return get(conn, uid)


def update(conn, user: User, body: dict, now: datetime) -> dict:
    f = _fields(conn, body, now)
    conn.execute(
        """
        UPDATE users SET name = %(name)s, display_name = %(display_name)s, birth_year = %(birth_year)s,
               region_code = %(region_code)s, profile_updated_at = %(now)s
         WHERE id = %(id)s
        """,
        {**f, "now": now, "id": user.id},
    )
    return get(conn, user.id)


def search_regions(conn, q: str | None) -> dict:
    q = (q or "").strip()
    if not q or len(q) > MAX_REGION_QUERY or "\0" in q:
        raise invalid(f"q는 1~{MAX_REGION_QUERY}자여야 합니다")
    rows = conn.execute(
        "SELECT code, name FROM regions WHERE strpos(name, %s) > 0 ORDER BY name, code LIMIT %s",
        (q, MAX_REGIONS),
    ).fetchall()
    return {"regions": rows}
