"""앱 로그인 토큰 확인 (#4). 로그인 수단(카카오·Apple 등)은 Auth 서버(Supabase Auth)가 맡고, B는 그 서버가
서명한 JWT만 확인합니다 (docs/tech-stack.md 2장). 토큰의 sub는 Auth 서버의 사용자 ID라서
auth_identities(provider='supabase', provider_uid=sub)로 우리 users.id를 찾습니다. 이 행은 가입(#39)이 만듦.
"""

import jwt

from .config import Settings
from .errors import ApiError

PROVIDER = "supabase"


def user_id(conn, token: str, settings: Settings) -> int:
    """토큰이 맞으면 users.id. 서명·만료·aud가 틀리거나, 이어 붙인 사용자가 없으면 401."""
    if not settings.auth_jwt_secret:
        raise ApiError(401, "UNAUTHORIZED", "로그인 토큰을 확인할 수 없습니다 (AUTH_JWT_SECRET 없음)")
    try:
        # shortcut: HS256 공유 비밀값만 받음. Auth 서버가 비대칭 키(JWKS)로 서명하게 되면 PyJWKClient로 바꿈
        claims = jwt.decode(token, settings.auth_jwt_secret, algorithms=["HS256"],
                            audience=settings.auth_jwt_audience, options={"require": ["sub", "exp"]})
    except jwt.InvalidTokenError:
        raise ApiError(401, "UNAUTHORIZED", "로그인 토큰이 맞지 않거나 만료되었습니다") from None
    row = conn.execute(
        "SELECT user_id FROM auth_identities WHERE provider = %s AND provider_uid = %s",
        (PROVIDER, str(claims["sub"])),
    ).fetchone()
    if row is None:
        raise ApiError(401, "UNAUTHORIZED", "가입하지 않은 계정입니다")
    return row["user_id"]
