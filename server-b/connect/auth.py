"""앱 로그인 토큰 확인 (#4). 로그인 수단(카카오·Apple 등)은 Auth 서버(Supabase Auth)가 맡고, B는 그 서버가
ES256으로 서명한 JWT만 확인합니다 (docs/tech-stack.md 2장). 공개 키는 AUTH_JWKS_URL에서 받아 캐시합니다.
토큰의 sub는 Auth 서버의 사용자 ID라서 auth_identities(provider='supabase', provider_uid=sub)로 우리 users.id를
찾습니다. 이 행은 가입(#39)이 만듦.
"""

from functools import lru_cache
from http.client import HTTPException
from threading import Lock
from time import monotonic

import jwt

from .config import Settings
from .errors import ApiError

PROVIDER = "supabase"
JWKS_TTL = 300
JWKS_STALE_TTL = 300
JWKS_REFRESH_INTERVAL = 30
JWKS_FETCH_TIMEOUT = 5
JWT_LEEWAY = 30


def auth_unavailable() -> ApiError:
    return ApiError(503, "AUTH_UNAVAILABLE", "로그인 확인 서버가 잠시 응답하지 않습니다")


def unauthorized() -> ApiError:
    return ApiError(401, "UNAUTHORIZED", "로그인 토큰이 맞지 않거나 만료됐습니다")


class JwksClient(jwt.PyJWKClient):
    def __init__(self, url: str):
        super().__init__(url, cache_jwk_set=False, timeout=JWKS_FETCH_TIMEOUT)
        self._lock = Lock()
        self._snapshot: tuple[float, dict[str, jwt.PyJWK]] = (0, {})
        self._retry_at = 0
        self._refresh_failed = False

    def get_signing_key(self, kid: str) -> jwt.PyJWK:
        expires_at, keys = self._snapshot
        if monotonic() < expires_at and kid in keys:
            return keys[kid]
        # Cache misses share an in-flight refresh, including on startup and after rotation.
        if not self._lock.acquire(timeout=JWKS_FETCH_TIMEOUT):
            raise auth_unavailable()
        try:
            now = monotonic()
            expires_at, keys = self._snapshot
            if now < expires_at and kid in keys:
                return keys[kid]
            if now >= self._retry_at:
                try:
                    refreshed_keys = {
                        key.key_id: key for key in self.get_signing_keys(refresh=True)
                        if key.algorithm_name == "ES256" and isinstance(key.key_id, str) and key.key_id
                    }
                    if not refreshed_keys:
                        raise jwt.PyJWKClientError("No ES256 signing keys")
                except (jwt.PyJWTError, OSError, HTTPException, ValueError, TypeError, AttributeError, KeyError, OverflowError):
                    self._refresh_failed = True
                else:
                    self._snapshot = (monotonic() + JWKS_TTL, refreshed_keys)
                    self._refresh_failed = False
                    keys = refreshed_keys
                finally:
                    self._retry_at = monotonic() + JWKS_REFRESH_INTERVAL
            if self._refresh_failed:
                # Failed refreshes never extend the lifetime of the last good key set.
                if kid in keys and monotonic() < expires_at + JWKS_STALE_TTL:
                    return keys[kid]
                raise auth_unavailable()
            if kid not in keys:
                raise unauthorized()
            return keys[kid]
        finally:
            self._lock.release()


_jwks_clients_lock = Lock()


@lru_cache
def _cached_jwks(url: str) -> JwksClient:
    return JwksClient(url)


def jwks(url: str) -> JwksClient:
    # Concurrent first calls must share the same client and refresh lock.
    with _jwks_clients_lock:
        return _cached_jwks(url)


def verified_subject(token: str, settings: Settings) -> str:
    if not settings.auth_jwks_url:
        raise ApiError(401, "UNAUTHORIZED", "로그인 토큰을 확인할 수 없습니다 (AUTH_JWKS_URL 없음)")
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "ES256" or not isinstance(kid, str) or not kid:
            raise unauthorized()
        key = jwks(settings.auth_jwks_url).get_signing_key(kid).key
        claims = jwt.decode(token, key, algorithms=["ES256"], leeway=JWT_LEEWAY,
                            audience=settings.auth_jwt_audience, options={"require": ["sub", "exp"]})
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
        raise unauthorized() from None
    if not claims["sub"] or "\x00" in claims["sub"]:
        raise unauthorized()
    return claims["sub"]


def user_id(conn, subject: str) -> int:
    row = conn.execute(
        "SELECT user_id FROM auth_identities WHERE provider = %s AND provider_uid = %s",
        (PROVIDER, subject),
    ).fetchone()
    if row is None:
        raise ApiError(401, "UNAUTHORIZED", "가입하지 않은 계정입니다")
    return row["user_id"]
