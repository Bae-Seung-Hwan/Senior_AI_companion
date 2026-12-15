"""server-b/migrations: 예전 schema.sql로 만든 DB에 넣으면 지금 schema.sql과 같아지는지."""

from pathlib import Path

from test_create_todo import AUTH, body

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"

# #107 전의 schema.sql (todos_no_dup이 반복도 보고, todos_user_date가 없음)
BEFORE_001 = """
DROP INDEX todos_user_date;
DROP INDEX todos_no_dup;
CREATE UNIQUE INDEX todos_no_dup ON todos (user_id, date, time, time_hint, title) NULLS NOT DISTINCT
    WHERE deleted_at IS NULL;
"""


# #109 전의 schema.sql (alerts.user_response에 helpline_requested가 없음)
BEFORE_002 = """
ALTER TABLE alerts DROP CONSTRAINT alerts_user_response_check;
ALTER TABLE alerts ADD CONSTRAINT alerts_user_response_check CHECK (user_response IN (
    'pending', 'call_119_requested', 'guardian_call_requested', 'guardian_check_requested', 'dismissed', 'no_response'));
"""

# 003 전 docs/db/schema.sql (auth_identities.provider에 supabase가 없음)
BEFORE_003 = """
ALTER TABLE auth_identities DROP CONSTRAINT auth_identities_provider_check;
ALTER TABLE auth_identities ADD CONSTRAINT auth_identities_provider_check CHECK (provider IN ('kakao', 'apple', 'google', 'phone'));
"""


def checks(db, table):
    rows = db.execute("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                      "WHERE conrelid = %s::regclass AND contype = 'c' ORDER BY 1", (table,)).fetchall()
    return [(r[0], r[1]) for r in rows]


def indexes(db):
    rows = db.execute("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'todos' ORDER BY 1").fetchall()
    return [(r[0], r[1]) for r in rows]


def migrate(db, name):
    db.execute((MIGRATIONS / name).read_text(encoding="utf-8"))


def test_001_옛_DB에_넣으면_새로_만든_DB와_같은_인덱스(db):
    fresh = indexes(db)
    db.execute(BEFORE_001)
    assert indexes(db) != fresh
    migrate(db, "001_todos_repeat_dup.sql")
    assert indexes(db) == fresh
    migrate(db, "001_todos_repeat_dup.sql")  # 두 번 넣어도 같음
    assert indexes(db) == fresh


def test_001_옛_DB에서_반복_뒤_같은_한_번짜리가_500이_아니라_201(db, client):
    db.execute(BEFORE_001)
    migrate(db, "001_todos_repeat_dup.sql")
    same = {"kind": "medication", "title": "혈압약", "date": "2026-12-03", "time": "21:00"}
    assert client.post("/todos", json=body(**same, repeat={"freq": "daily"}), headers=AUTH).status_code == 201
    assert client.post("/todos", json=body(**same), headers=AUTH).status_code == 201


def test_002_옛_DB에_넣으면_새로_만든_DB와_같은_CHECK(db):
    fresh = checks(db, "alerts")
    db.execute(BEFORE_002)
    assert checks(db, "alerts") != fresh
    migrate(db, "002_alerts_helpline.sql")
    assert checks(db, "alerts") == fresh
    migrate(db, "002_alerts_helpline.sql")  # 두 번 넣어도 같음
    assert checks(db, "alerts") == fresh


def test_003_옛_DB에_넣으면_새로_만든_DB와_같은_CHECK(db):
    fresh = checks(db, "auth_identities")
    db.execute(BEFORE_003)
    assert checks(db, "auth_identities") != fresh
    migrate(db, "003_auth_identities_supabase.sql")
    assert checks(db, "auth_identities") == fresh
    migrate(db, "003_auth_identities_supabase.sql")  # 두 번 넣어도 같음
    assert checks(db, "auth_identities") == fresh
