"""A 서버 DB: PostgreSQL(Supabase)의 `companion` 스키마 (docs/tech-stack.md 2장, #18).

`DATABASE_URL`을 주면 대화 기록·못 보낸 6-2 기록·못 보낸 긴급 알림을 여기에 둔다. Render는 배포·재시작마다
디스크를 지우므로, 파일에 두면 B 장애 중에 쌓인 것과 대화 기록이 사라진다. 주지 않으면 지금처럼 파일을 쓴다 (로컬 개발).

- 스키마는 `server/db/companion.sql`. 서버가 켜질 때 ensure_schema()로 넣는다 (여러 번 해도 같음)
- Render(싱가포르)와 DB(서울) 사이 왕복이 70~80ms라, 말 한 마디를 처리하는 동안의 왕복 수를 줄인다
  (기록 한 번은 한 문장. BEGIN·COMMIT을 따로 보내지 않음)
- 연결은 풀 하나를 모든 어르신 세션이 같이 쓴다. DB가 멈춰도 대화는 이어 가야 해서, 쓰는 쪽(store·queue·outbox)은
  DB 오류를 경고로만 남긴다
- **회로 차단기**: 연결이 안 되면(연결 빌리기 3초 초과·연결 끊김) COOLDOWN 동안은 DB를 부르지 않고 바로 DbUnavailable을
  낸다. 그러지 않으면 DB가 멈춘 동안 한 마디마다 DB를 부르는 횟수 × 3초씩 늦게 대답한다 (넘어지셨을 때의 경고도, #98 B 리뷰)
- 대화 원문이 들어가므로 로그에 SQL 값을 남기지 않는다 (예외는 종류만 남김)
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path

import psycopg

SCHEMA_SQL = Path(__file__).resolve().parents[1] / "db" / "companion.sql"
CONNECT_TIMEOUT = 3  # 초. DB 서버에 붙는 시간
BORROW_TIMEOUT = 3.0  # 초. 풀에서 연결을 빌리는 시간 (다 쓰고 있거나 DB가 죽었을 때 말 처리를 오래 막지 않게)
COOLDOWN = 30.0  # 초. 연결이 안 되면 이만큼은 DB를 부르지 않음 (서버의 다시 보내기 주기와 같음)


class DbUnavailable(Exception):
    """DB가 멈췄다고 보고 잠시 부르지 않는 중 (회로 차단기)."""


class Db:
    def __init__(self, url: str, *, min_size: int = 1, max_size: int = 10, clock=time.monotonic):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(
            url,
            min_size=min_size,
            max_size=max_size,
            timeout=BORROW_TIMEOUT,
            # prepare_threshold=None: 쿼리를 서버에 미리 준비시키지 않음. Supabase 풀러의 transaction 모드(6543)는
            # prepared statement를 지원하지 않아서, 켜 두면 같은 쿼리를 다섯 번째 부를 때부터 실패함
            kwargs={"autocommit": True, "row_factory": dict_row, "connect_timeout": CONNECT_TIMEOUT,
                    "prepare_threshold": None},
            name="companion",
            open=True,
        )
        self.clock = clock
        self._lock = threading.Lock()
        self._down_until = 0.0

    @property
    def down(self) -> bool:
        with self._lock:
            return self.clock() < self._down_until

    @contextmanager
    def connection(self):
        """`with db.connection() as conn:` (autocommit. 여러 문장을 한 번에 하려면 `with conn.transaction():`).

        DB가 멈췄다고 본 동안에는 기다리지 않고 DbUnavailable. 연결 문제(OperationalError, 풀 시간 초과)가 나면
        그때부터 COOLDOWN 동안 그렇게 본다. 쿼리 자체의 오류(제약 위반 등)는 연결 문제로 보지 않는다.
        """
        if self.down:
            raise DbUnavailable
        try:
            with self.pool.connection() as conn:
                yield conn
        except psycopg.OperationalError:  # psycopg_pool.PoolTimeout도 여기 들어감
            with self._lock:
                self._down_until = self.clock() + COOLDOWN
            raise

    def ensure_schema(self) -> None:
        with self.connection() as conn:
            conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))

    def close(self) -> None:
        self.pool.close()


def clean_text(value: str) -> str:
    """PostgreSQL text·jsonb에는 NUL(\\x00)을 넣을 수 없어서 뺀다 (넣으면 그 기록 전체가 실패함)."""
    return value.replace("\x00", "")


def clean_json(value):
    """dict·list 안의 글자에서 NUL을 뺀 사본."""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, dict):
        return {clean_text(k) if isinstance(k, str) else k: clean_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    return value
