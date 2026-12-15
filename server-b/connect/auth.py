"""앱 로그인 토큰 확인 (#4). 로그인 수단(카카오·Apple 등)은 Auth 서버(Supabase Auth)가 맡고, B는 그 서버가
ES256으로 서명한 JWT만 확인합니다 (docs/tech-stack.md 2장). 공개 키는 AUTH_JWKS_URL에서 받아 캐시합니다.
토큰의 sub는 Auth 서버의 사용자 ID라서 auth_identities(provider='supabase', provider_uid=sub)로 우리 users.id를
찾습니다. 이 행은 가입(#39)이 만듦.
"""

from functools import lru_cache

import jwt

from .config import Settings
from .errors import ApiError

PROVIDER = "supabase"


@lru_cache
def jwks(url: str) -> jwt.PyJWKClient:
    # 키 모음을 5분 캐시하고, 모르는 kid가 오면(키 교체) 다시 받음
    return jwt.PyJWKClient(url, cache_jwk_set=True, lifespan=300, timeout=5)


def user_id(conn, token: str, settings: Settings) -> int:
    """토큰이 맞으면 users.id. 서명·만료·aud가 틀리거나, 이어 붙인 사용자가 없으면 401. 키를 못 받으면 503."""
    if not settings.auth_jwks_url:
        raise ApiError(401, "UNAUTHORIZED", "로그인 토큰을 확인할 수 없습니다 (AUTH_JWKS_URL 없음)")
    try:
        key = jwks(settings.auth_jwks_url).get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["ES256"],
                            audience=settings.auth_jwt_audience, options={"require": ["sub", "exp"]})
    except jwt.PyJWKClientConnectionError:
        # 401이면 앱이 로그아웃시킬 수 있어서, Auth 서버 장애는 잠깐 실패로 돌려줌
        raise ApiError(503, "AUTH_UNAVAILABLE", "로그인 확인 서버에 잠시 닿지 않습니다") from None
    except jwt.PyJWTError:
        raise ApiError(401, "UNAUTHORIZED", "로그인 토큰이 맞지 않거나 만료되었습니다") from None
    row = conn.execute(
        "SELECT user_id FROM auth_identities WHERE provider = %s AND provider_uid = %s",
        (PROVIDER, str(claims["sub"])),
    ).fetchone()
    if row is None:
        raise ApiError(401, "UNAUTHORIZED", "가입하지 않은 계정입니다")
    return row["user_id"]
