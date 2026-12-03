"""테스트는 실제 PostgreSQL에서 돕니다 (TEST_DATABASE_URL). 테스트마다 public 스키마를 지우고
docs/db/schema.sql + db/seed_demo.sql을 새로 넣습니다. 그 DB의 다른 데이터는 지워지니 테스트 전용 DB를 쓰세요."""

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient

from connect.config import Settings
from connect.main import create_app, get_now

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = (ROOT / "docs" / "db" / "schema.sql").read_text(encoding="utf-8")
SEED = (ROOT / "server-b" / "db" / "seed_demo.sql").read_text(encoding="utf-8")
KST = ZoneInfo("Asia/Seoul")
SERVER_KEY = "test-server-key"


@pytest.fixture(scope="session")
def db_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("CI에서는 TEST_DATABASE_URL이 필요합니다")
        pytest.skip("TEST_DATABASE_URL이 없어서 DB 테스트를 건너뜀 (README 참고)")
    return url


@pytest.fixture
def db(db_url):
    """깨끗한 스키마 + 시연 사용자(u_123 어르신, u_789 보호자). 테스트에서 직접 SQL을 볼 때 씀."""
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(SCHEMA)
        conn.execute(SEED)
        yield conn


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def set(self, *args):
        self.now = datetime(*args, tzinfo=KST)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 3, 10, 0, tzinfo=KST))  # 목요일 오전 10시


def make_client(db_url, clock, **settings):
    app = create_app(Settings(database_url=db_url, **{"dev": True, "server_key": SERVER_KEY, **settings}))
    app.dependency_overrides[get_now] = lambda: clock.now
    return TestClient(app)


@pytest.fixture
def client(db, db_url, clock):
    with make_client(db_url, clock) as c:
        yield c
