"""B 서버 설정. 모두 환경 변수에서 읽습니다 (Render 환경 변수, 로컬은 셸에서).

| 변수 | 뜻 |
| --- | --- |
| `DATABASE_URL` | PostgreSQL 주소 (Supabase 또는 로컬). 필수 |
| `CONNECT_ENV` | `dev`면 로컬 개발: A 키 없이도 받고, 앱 API가 `user_id`를 그대로 믿음. 그 밖의 값(기본 `prod`)은 아래 둘을 지킴 |
| `B_SERVER_KEY` | A → B 호출의 서버끼리 키 (`Authorization: Bearer …`, docs/tech-stack.md 2장). `prod`에서는 필수 |
| `CORS_ORIGINS` | 웹으로 띄운 앱 주소 (쉼표로 여럿). 기본은 Expo 웹 개발 주소 |
| `B_NOTIFIER` | 할 일 알림 스레드 (#47). `log`(기본): 보낼 때가 되면 로그만 남김, `off`: 켜지 않음 (Expo 푸시는 계정이 생기면) |
"""

import os
from dataclasses import dataclass

DEFAULT_CORS = ("http://localhost:8081", "http://127.0.0.1:8081")
NOTIFIERS = ("off", "log")


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str
    dev: bool = False
    server_key: str | None = None
    cors_origins: tuple[str, ...] = DEFAULT_CORS
    notifier: str = "off"  # 테스트에서 create_app(Settings(...))으로 만들 때는 스레드를 켜지 않음

    def __post_init__(self):
        if not self.database_url:
            raise ConfigError("DATABASE_URL이 필요합니다")
        if not self.dev and not self.server_key:
            # 키 없이 배포되면 누구나 어르신 계정에 할 일을 넣을 수 있음
            raise ConfigError("B_SERVER_KEY가 필요합니다 (로컬 개발이면 CONNECT_ENV=dev)")
        if self.notifier not in NOTIFIERS:
            raise ConfigError(f"B_NOTIFIER는 {' / '.join(NOTIFIERS)} 중 하나여야 합니다")


def load_settings(env=os.environ) -> Settings:
    origins = env.get("CORS_ORIGINS")
    return Settings(
        database_url=env.get("DATABASE_URL", ""),
        dev=env.get("CONNECT_ENV", "prod") == "dev",
        server_key=env.get("B_SERVER_KEY") or None,
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()) if origins else DEFAULT_CORS,
        notifier=env.get("B_NOTIFIER") or "log",
    )
