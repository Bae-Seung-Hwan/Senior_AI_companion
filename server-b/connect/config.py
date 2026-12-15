"""B 서버 설정. 모두 환경 변수에서 읽습니다 (Render 환경 변수, 로컬은 셸에서).

| 변수 | 뜻 |
| --- | --- |
| `DATABASE_URL` | PostgreSQL 주소 (Supabase 또는 로컬). 필수 |
| `CONNECT_ENV` | `dev`면 로컬 개발: A 키 없이도 받고, 앱 API가 `user_id`를 그대로 믿음. 그 밖의 값(기본 `prod`)은 아래 둘을 지킴 |
| `B_SERVER_KEY` | A → B 호출의 서버끼리 키 (`Authorization: Bearer …`, docs/tech-stack.md 2장). `prod`에서는 필수 |
| `CORS_ORIGINS` | 웹으로 띄운 앱 주소 (쉼표로 여럿). 기본은 Expo 웹 개발 주소 |
| `AUTH_JWKS_URL` | 앱 로그인 토큰(JWT, ES256)을 확인할 공개 키 주소 (#4, 예: `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`). 없으면 토큰을 받지 않아서 배포에서는 앱 API가 401 |
| `AUTH_JWT_AUDIENCE` | 토큰의 `aud`. 기본 `authenticated` (Supabase가 로그인한 사용자 토큰에 넣는 값) |
| `B_NOTIFIER` | 할 일 알림 스레드 (#47). `log`: 보낼 때가 되면 로그만 남김 (`dev`의 기본), `off`: 켜지 않음 (그 밖의 기본). Expo 푸시는 계정이 생기면. **`log`·`off`는 폰에 보내지 않아서** 등록 응답의 `reminder`는 늘 false |
"""

import os
from dataclasses import dataclass

DEFAULT_CORS = ("http://localhost:8081", "http://127.0.0.1:8081")
NOTIFIERS = ("off", "log")
# 폰에 실제로 보내는 발송기. 아직 없음 (Expo 푸시가 생기면 "expo"). 이게 아니면 A에게 reminder: false를 줌:
# "알려 드릴게요"라고 했는데 폰이 안 울리면 안 되므로 (#90 A 재리뷰)
DELIVERING: frozenset[str] = frozenset()


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str
    dev: bool = False
    server_key: str | None = None
    cors_origins: tuple[str, ...] = DEFAULT_CORS
    auth_jwks_url: str | None = None
    auth_jwt_audience: str = "authenticated"
    notifier: str = "off"  # 테스트에서 create_app(Settings(...))으로 만들 때는 스레드를 켜지 않음

    def __post_init__(self):
        if not self.database_url:
            raise ConfigError("DATABASE_URL이 필요합니다")
        if not self.dev and not self.server_key:
            # 키 없이 배포되면 누구나 어르신 계정에 할 일을 넣을 수 있음
            raise ConfigError("B_SERVER_KEY가 필요합니다 (로컬 개발이면 CONNECT_ENV=dev)")
        if self.notifier not in NOTIFIERS:
            raise ConfigError(f"B_NOTIFIER는 {' / '.join(NOTIFIERS)} 중 하나여야 합니다")

    @property
    def delivers(self) -> bool:
        """알림이 실제로 폰에 가는지. 등록 응답의 reminder는 이게 true일 때만 true"""
        return self.notifier in DELIVERING


def load_settings(env=os.environ) -> Settings:
    origins = env.get("CORS_ORIGINS")
    dev = env.get("CONNECT_ENV", "prod") == "dev"
    return Settings(
        database_url=env.get("DATABASE_URL", ""),
        dev=dev,
        server_key=env.get("B_SERVER_KEY") or None,
        auth_jwks_url=env.get("AUTH_JWKS_URL") or None,
        auth_jwt_audience=env.get("AUTH_JWT_AUDIENCE") or "authenticated",
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()) if origins else DEFAULT_CORS,
        # 배포에서는 기본으로 끔: log는 보내지 않고 줄을 "보냄"으로 적어서, 켜 두면 기록만 보냄이 되고 폰은 안 울림
        notifier=env.get("B_NOTIFIER") or ("log" if dev else "off"),
    )
