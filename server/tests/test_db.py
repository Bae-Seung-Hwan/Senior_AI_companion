"""DB 저장 (#18): 대화 기록·못 보낸 6-2·못 보낸 긴급 알림이 companion 스키마에 남고, 서버를 다시 켜도 이어진다.

실제 PostgreSQL에서 돈다 (TEST_DATABASE_URL). 테스트마다 companion 스키마를 지우고 server/db/companion.sql을 다시
넣으니 테스트 전용 DB를 쓴다. 로컬에서 주소가 없으면 건너뛰고, CI에서는 실패로 본다.

    docker run -d --name companion-test-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=companion_test \\
        -p 55432:5432 postgres:17
    TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:55432/companion_test python -m unittest tests.test_db
"""

import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path

from companion.chat.store import AI, SENIOR, ConversationLog, DbConversationLog
from companion.clock import KST
from companion.safety.b_client import REJECTED, UNAVAILABLE, AlertResult
from companion.safety.outbox import AlertOutbox, PendingAlert, RecoveredAlerts
from companion.usage import b_client as usage
from companion.usage.b_client import RECORDED, USER_NOT_FOUND, UsageResult
from companion.usage.queue import DbRecordQueue, PendingRecords

from tests.test_safety import SCAM, FakeAlertApi, conversation, verdict
from tests.test_usage import FakeUsageApi

URL = os.environ.get("TEST_DATABASE_URL")
if not URL and os.environ.get("CI"):
    raise RuntimeError("CI에서는 TEST_DATABASE_URL이 필요합니다 (DB 테스트를 건너뛰지 않게)")

NOW = dt.datetime(2026, 12, 7, 10, 0, tzinfo=KST)


@unittest.skipUnless(URL, "TEST_DATABASE_URL이 없어서 DB 테스트를 건너뜀 (파일 머리말 참고)")
class DbTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from companion.db import Db

        cls.db = Db(URL, max_size=4)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        with self.db.connection() as conn:
            conn.execute("DROP SCHEMA IF EXISTS companion CASCADE")
        self.db.ensure_schema()

    def rows(self, sql, *args):
        with self.db.connection() as conn:
            return conn.execute(sql, args).fetchall()


class BrokenDb:
    """DB가 멈춘 상황: 연결을 빌리면 실패."""

    def connection(self):
        raise ConnectionError("db down")


class CountingDb:
    """DB까지 보낸 문장 수를 센다 (서버·DB 사이 왕복 수)."""

    def __init__(self, db):
        self.db, self.statements = db, 0

    def connection(self):
        outer = self

        class Conn:
            def __init__(self, conn):
                self.conn = conn

            def execute(self, *args, **kwargs):
                outer.statements += 1
                return self.conn.execute(*args, **kwargs)

        class Borrow:
            def __enter__(self):
                self.cm = outer.db.connection()
                return Conn(self.cm.__enter__())

            def __exit__(self, *exc):
                return self.cm.__exit__(*exc)

        return Borrow()


class SchemaTest(DbTestCase):
    def test_쿼리를_미리_준비시키지_않음(self):
        # Supabase 풀러 transaction 모드는 prepared statement를 지원하지 않음
        with self.db.connection() as conn:
            self.assertIsNone(conn.prepare_threshold)
            for _ in range(8):
                conn.execute("SELECT count(*) FROM companion.turns WHERE user_id = %s", ("u_123",))
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM pg_prepared_statements").fetchone()["n"], 0)

    def test_스키마는_여러_번_넣어도_됨(self):
        self.db.ensure_schema()  # 서버를 다시 켤 때마다 넣음
        tables = {r["table_name"] for r in self.rows(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'companion'")}
        self.assertEqual(tables, {"conversations", "turns", "usage_queue", "alert_outbox"})


def talk(log, at=NOW):
    """두 대화 (두 번째는 자정 넘어 이어짐) + 다음 날 대화 하나."""
    day2 = at + dt.timedelta(days=1)
    log.record(conversation_id="c_1", started_at=at, speaker=SENIOR, text="오늘 병원 다녀왔어", at=at)
    log.record(conversation_id="c_1", started_at=at, speaker=AI, text="잘 다녀오셨어요?", at=at, handled_by="chat")
    late = at.replace(hour=23, minute=55)
    log.record(conversation_id="c_2", started_at=late, speaker=SENIOR, text="잠이 안 와", at=late)
    log.record(conversation_id="c_2", started_at=late, speaker=AI, text="따뜻한 물 한 잔 어떠세요?",
               at=late + dt.timedelta(minutes=10), handled_by="chat")  # 자정 넘김: 시작한 날에 남음
    log.record(conversation_id="c_3", started_at=day2, speaker=SENIOR, text="내일 치과 가", at=day2)


class ConversationLogTest(DbTestCase):
    def test_파일_기록과_같은_결과(self):
        with tempfile.TemporaryDirectory() as tmp:
            file_log, db_log = ConversationLog("u_123", Path(tmp)), DbConversationLog("u_123", self.db)
            talk(file_log)
            talk(db_log)
            day1, day2 = NOW.date(), NOW.date() + dt.timedelta(days=1)
            for name, call in [
                ("turns", lambda log: log.turns("c_2")),
                ("earlier_today", lambda log: log.earlier_today("c_2", day1)),
                ("earlier_today limit", lambda log: log.earlier_today("c_2", day1, limit=1)),
                ("earlier_today 0", lambda log: log.earlier_today("c_2", day1, limit=0)),
                ("recent_senior", lambda log: log.recent_senior(day2)),
                ("recent_senior limit", lambda log: log.recent_senior(day2, limit=2)),
                ("recent_senior days", lambda log: log.recent_senior(day2, days=1)),
            ]:
                with self.subTest(name):
                    self.assertEqual(call(db_log), call(file_log))
            # 하루 요약 배치가 읽는 형식도 파일과 같음
            self.assertEqual(db_log.day(day1), file_log._load(day1))

    def test_다른_어르신의_기록은_섞이지_않음(self):
        a, b = DbConversationLog("u_123", self.db), DbConversationLog("u_456", self.db)
        a.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="나", at=NOW)
        b.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="남", at=NOW)  # 같은 id여도
        self.assertEqual(a.turns("c_1"), [(SENIOR, "나")])
        self.assertEqual(b.recent_senior(NOW.date()), [(NOW.date(), "남")])

    def test_NUL이_든_말도_기록(self):
        log = DbConversationLog("u_123", self.db)
        log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="약\x00 먹었어", at=NOW)
        self.assertEqual(log.turns("c_1"), [(SENIOR, "약 먹었어")])

    def test_기록_한_번은_DB_왕복_한_번(self):
        # 서버(싱가포르)와 DB(서울) 사이 왕복이 70~80ms라 말 한 마디마다 왕복을 줄임
        counting = CountingDb(self.db)
        log = DbConversationLog("u_123", counting)
        log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="안녕", at=NOW)  # 새 대화
        log.record(conversation_id="c_1", started_at=NOW, speaker=AI, text="안녕하세요", at=NOW, handled_by="chat")
        self.assertEqual(counting.statements, 2)
        self.assertEqual(log.turns("c_1"), [(SENIOR, "안녕"), (AI, "안녕하세요")])
        self.assertEqual(len(self.rows("SELECT 1 FROM companion.conversations")), 1)

    def test_다시_켜도_기록이_남음(self):
        DbConversationLog("u_123", self.db).record(conversation_id="c_1", started_at=NOW, speaker=SENIOR,
                                                   text="안녕", at=NOW)
        self.assertEqual(DbConversationLog("u_123", self.db).turns("c_1"), [(SENIOR, "안녕")])

    def test_DB가_멈춰도_대화는_계속되고_살아나면_순서대로_넣음(self):
        log = DbConversationLog("u_123", BrokenDb())
        with self.assertLogs("companion.chat.store", "WARNING"):
            log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="안녕", at=NOW)
            log.record(conversation_id="c_1", started_at=NOW, speaker=AI, text="안녕하세요", at=NOW)
            # 멈춘 동안에도 이번 대화의 맥락에는 들어감
            self.assertEqual(log.turns("c_1"), [(SENIOR, "안녕"), (AI, "안녕하세요")])
            self.assertEqual(log.flush(), 2)
        log.db = self.db  # DB가 살아남
        log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="밥 먹었어", at=NOW)  # 밀린 것과 같이
        self.assertEqual(log.flush(), 0)
        self.assertEqual(DbConversationLog("u_123", self.db).turns("c_1"),
                         [(SENIOR, "안녕"), (AI, "안녕하세요"), (SENIOR, "밥 먹었어")])

    def test_DB가_멈춘_동안_세션의_30초_주기가_넣음(self):
        log = DbConversationLog("u_123", BrokenDb())
        with self.assertLogs("companion.chat.store", "WARNING"):
            log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="안녕", at=NOW)
        log.db = self.db
        self.assertEqual(log.flush(), 0)
        self.assertEqual(log.pending, [])
        self.assertEqual(DbConversationLog("u_123", self.db).turns("c_1"), [(SENIOR, "안녕")])


def body(n):
    return {"request_id": f"r-{n}", "user_id": "u_123", "conversation_id": f"c_{n}",
            "started_at": NOW.isoformat()}


class RecordQueueTest(DbTestCase):
    def queue(self, user_id="u_123", db=None, now=NOW):
        return DbRecordQueue(db or self.db, user_id, clock=lambda: now)

    def sender(self, api, now=NOW):
        return PendingRecords(self.db, api, clock=lambda: now)

    def queued(self):
        return [r["request_id"] for r in self.rows("SELECT request_id FROM companion.usage_queue ORDER BY queued_at")]

    def test_같은_request_id는_한_번만(self):
        q = self.queue()
        q.add(body(1))
        q.add(body(1))
        self.assertEqual(len(q), 1)

    def test_다시_켜면_어르신이_말하지_않아도_보내고_지움(self):
        # 재배포 전에 쌓인 6-2: 어르신 세션은 다시 말해야 생기므로, 서버 전체에서 보냄 (#98 B 리뷰)
        self.queue().add(body(1))
        self.queue("u_456").add({**body(2), "user_id": "u_456"})
        self.queue().add(body(3))
        api = FakeUsageApi(record=[UsageResult(RECORDED), UsageResult(RECORDED), UsageResult(usage.UNAVAILABLE)])
        self.assertEqual(self.sender(api).flush(), 1)  # 서버를 다시 켠 뒤, 세션 없이
        self.assertEqual([b["request_id"] for b, _ in api.recorded], ["r-1", "r-2", "r-3"])
        self.assertEqual(self.queued(), ["r-3"])

    def test_거절은_다시_보내지_않음(self):
        self.queue().add(body(1))
        self.assertEqual(self.sender(FakeUsageApi(record=[UsageResult(USER_NOT_FOUND)])).flush(), 0)
        self.assertEqual(self.queued(), [])

    def test_24시간이_지나면_버림(self):
        self.queue().add(body(1))
        api = FakeUsageApi()
        self.assertEqual(self.sender(api, now=NOW + dt.timedelta(hours=25)).flush(), 0)
        self.assertEqual(api.recorded, [])
        self.assertEqual(self.queued(), [])

    def test_세션_flush는_DB에_든_것을_보내지_않음(self):
        # DB에 든 것은 PendingRecords가 맡음 (두 곳에서 보내지 않게)
        self.queue().add(body(1))
        api = FakeUsageApi()
        self.assertEqual(self.queue().flush(api), 0)
        self.assertEqual(api.recorded, [])
        self.assertEqual(self.queued(), ["r-1"])

    def test_DB가_멈추면_메모리에_두었다가_DB로_옮김(self):
        q = self.queue(db=BrokenDb())
        with self.assertLogs("companion.usage.queue", "WARNING"):
            q.add(body(1))
            # DB가 아직 멈췄으면 메모리에서 바로 보냄 (B도 못 받으면 남김)
            self.assertEqual(q.flush(FakeUsageApi(record=[UsageResult(usage.UNAVAILABLE)])), 1)
        q.db = self.db  # DB가 살아남 → DB로 옮기고, 보내는 것은 PendingRecords
        api = FakeUsageApi()
        self.assertEqual(q.flush(api), 0)
        self.assertEqual(api.recorded, [])
        self.assertEqual(self.queued(), ["r-1"])

    def test_DB도_B도_멈추면_메모리에서_보냄(self):
        q = self.queue(db=BrokenDb())
        with self.assertLogs("companion.usage.queue", "WARNING"):
            q.add(body(1))
            api = FakeUsageApi()
            self.assertEqual(q.flush(api), 0)
        self.assertEqual([b["request_id"] for b, _ in api.recorded], ["r-1"])


class CircuitBreakerTest(unittest.TestCase):
    """DB가 멈추면 한 번만 기다리고, 그 뒤로는 기다리지 않는다 (#98 B 리뷰: 한 마디에 6~12초 늦던 것)."""

    @classmethod
    def setUpClass(cls):
        from companion.db import Db

        cls.now = [0.0]
        cls.dead = Db("postgresql://postgres:postgres@127.0.0.1:1/none", min_size=0, max_size=1,
                      clock=lambda: cls.now[0])

    @classmethod
    def tearDownClass(cls):
        cls.dead.close()

    def test_멈춘_DB는_한_번만_기다리고_대화는_빠름(self):
        import time

        from companion.db import COOLDOWN, DbUnavailable

        log = DbConversationLog("u_123", self.dead)
        start = time.monotonic()
        with self.assertLogs("companion.chat.store", "WARNING"):
            # 한 마디: 기록(어르신) → 맥락 두 번 → 기록(AI). 예전에는 4 × 3초
            log.record(conversation_id="c_1", started_at=NOW, speaker=SENIOR, text="넘어졌어", at=NOW)
            log.turns("c_1")
            log.earlier_today("c_1", NOW.date())
            log.record(conversation_id="c_1", started_at=NOW, speaker=AI, text="괜찮으세요?", at=NOW)
        self.assertLess(time.monotonic() - start, 4.5)  # 처음 한 번만 (연결 빌리기 3초)
        start = time.monotonic()
        with self.assertRaises(DbUnavailable), self.dead.connection():
            pass
        self.assertLess(time.monotonic() - start, 0.1)  # 멈춘 동안은 바로
        self.now[0] += COOLDOWN + 1  # 쉬는 시간이 지나면 다시 붙어 봄
        self.assertFalse(self.dead.down)


@unittest.skipUnless(URL, "TEST_DATABASE_URL이 없어서 DB 테스트를 건너뜀")
class CircuitBreakerQueryErrorTest(DbTestCase):
    def test_쿼리_오류는_DB가_멈춘_것으로_보지_않음(self):
        import psycopg

        with self.assertRaises(psycopg.errors.UndefinedTable), self.db.connection() as conn:
            conn.execute("SELECT * FROM companion.nothing")
        self.assertFalse(self.db.down)

class AlertOutboxTest(DbTestCase):
    def outbox_rows(self):
        return self.rows("SELECT request_id, alert_id, response_body, response_sent, owner"
                         " FROM companion.alert_outbox ORDER BY request_id")

    def flow(self, api, outbox):
        c = conversation(verdict(), api=api)
        c.outbox = outbox
        return c

    def test_바로_보내지면_DB에_쓰지_않음(self):
        c = self.flow(FakeAlertApi(), AlertOutbox(self.db))
        c.handle(SCAM)
        c.handle("알았어, 딸한테 물어볼게")
        self.assertEqual(self.outbox_rows(), [])

    def test_못_보낸_4_1은_다시_켠_서버가_보냄(self):
        down = FakeAlertApi(create=[AlertResult(UNAVAILABLE)])
        old = AlertOutbox(self.db)
        self.flow(down, old).handle(SCAM)
        [row] = self.outbox_rows()
        self.assertEqual((row["request_id"], row["alert_id"], row["owner"]), ("rid-1", None, old.owner))

        # 서버가 꺼졌다 켜짐: 새 owner가 넘겨받아 같은 request_id로 보냄
        api = FakeAlertApi()
        recovered = RecoveredAlerts(AlertOutbox(self.db), api, clock=lambda: NOW)
        self.assertEqual(recovered.adopt(), 1)
        self.assertEqual(recovered.flush(), 0)
        self.assertEqual([b["request_id"] for b in api.created], ["rid-1"])
        self.assertEqual(api.created[0]["evidence"]["text"], SCAM)
        self.assertEqual(self.outbox_rows(), [])

    def test_못_보낸_4_2도_다시_켠_서버가_보냄(self):
        api = FakeAlertApi(respond=[AlertResult(UNAVAILABLE)])
        c = self.flow(api, AlertOutbox(self.db))
        c.handle(SCAM)
        c.handle("알았어, 딸한테 물어볼게")
        [row] = self.outbox_rows()
        self.assertEqual((row["alert_id"], row["response_body"]["request_id"], row["response_sent"]),
                         ("al_001", "rid-2", False))

        api2 = FakeAlertApi()
        recovered = RecoveredAlerts(AlertOutbox(self.db), api2, clock=lambda: NOW)
        recovered.adopt()
        self.assertEqual(recovered.flush(), 0)
        self.assertEqual(api2.created, [])  # 4-1은 이미 감
        self.assertEqual([(a, b["request_id"]) for a, b in api2.responded], [("al_001", "rid-2")])
        self.assertEqual(self.outbox_rows(), [])

    def test_같은_서버가_나중에_보내면_줄을_지움(self):
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE)])
        c = self.flow(api, AlertOutbox(self.db))
        c.handle(SCAM)
        self.assertEqual(len(self.outbox_rows()), 1)
        self.assertEqual(c.flush(), 0)  # 30초 주기에 B가 살아남
        self.assertEqual(self.outbox_rows(), [])

    def test_넘겨받은_뒤_옛_서버에서_생긴_4_2도_보냄(self):
        # #98 B 리뷰 경우 2: 옛 서버는 4-1을 못 보냄 → 새 서버가 켜지며 넘겨받음 → 옛 서버에서 어르신이 대답(4-2)
        old = self.flow(FakeAlertApi(create=[AlertResult(UNAVAILABLE)]), AlertOutbox(self.db, owner="old"))
        old.handle(SCAM)
        api = FakeAlertApi()
        new = RecoveredAlerts(AlertOutbox(self.db, owner="new"), api, clock=lambda: NOW)
        self.assertEqual(new.adopt(), 1)
        old.handle("알았어, 딸한테 물어볼게")  # 4-1이 아직이라 4-2는 줄에만 더해 둠
        [row] = self.outbox_rows()
        self.assertEqual((row["owner"], row["response_body"]["request_id"]), ("new", "rid-2"))  # 주인은 그대로

        self.assertEqual(new.flush(), 0)  # B가 살아남
        self.assertEqual([b["request_id"] for b in api.created], ["rid-1"])
        self.assertEqual([(a, b["request_id"]) for a, b in api.responded], [("al_001", "rid-2")])
        self.assertEqual(self.outbox_rows(), [])

    def test_보내는_사이_옛_서버가_4_2를_더하면_지우지_않고_다음에_보냄(self):
        old = self.flow(FakeAlertApi(create=[AlertResult(UNAVAILABLE)]), AlertOutbox(self.db, owner="old"))
        old.handle(SCAM)

        class Racing(FakeAlertApi):
            def create(self, body):
                result = super().create(body)
                old.handle("알았어, 딸한테 물어볼게")  # 새 서버가 줄을 읽은 뒤, 지우기 전에
                return result

        api = Racing()
        new = RecoveredAlerts(AlertOutbox(self.db, owner="new"), api, clock=lambda: NOW)
        new.adopt()
        self.assertEqual(new.flush(), 1)  # 4-1은 갔지만 그 사이 4-2가 생김 → 지우지 않음
        [row] = self.outbox_rows()
        self.assertEqual((row["alert_id"], row["response_body"]["request_id"]), ("al_001", "rid-2"))
        self.assertEqual(new.flush(), 0)  # 다음 차례에 다시 읽어 4-2를 보냄
        self.assertEqual([(a, b["request_id"]) for a, b in api.responded], [("al_001", "rid-2")])
        self.assertEqual(len(api.created), 1)
        self.assertEqual(self.outbox_rows(), [])

    def test_자기가_남긴_줄은_넘겨받지_않음(self):
        outbox = AlertOutbox(self.db)
        self.flow(FakeAlertApi(create=[AlertResult(UNAVAILABLE)]), outbox).handle(SCAM)
        self.assertEqual(RecoveredAlerts(outbox, FakeAlertApi()).adopt(), 0)  # 메모리에서 보내는 중

    def test_배포_중_늦게_꺼진_서버의_줄도_주기마다_넘겨받음(self):
        # 새 서버가 켜진 뒤에 옛 서버가 남기고 꺼진 줄: 켤 때는 없었지만 30초 주기에 넘겨받아야 함
        recovered = RecoveredAlerts(AlertOutbox(self.db), FakeAlertApi(), clock=lambda: NOW)
        self.assertEqual(recovered.adopt(), 0)  # 켤 때
        AlertOutbox(self.db, owner="old").keep(PendingAlert("rid-old", "u_123", {"request_id": "rid-old", "severity": "high"}))
        AlertOutbox(self.db, owner="live").keep(PendingAlert("rid-live", "u_123", {"request_id": "rid-live", "severity": "high"}))
        with self.db.connection() as conn:  # 옛 서버는 3분째 손대지 않음 = 꺼짐. live는 방금 고쳐 씀 = 살아 있음
            conn.execute("UPDATE companion.alert_outbox SET updated_at = now() - interval '3 minutes'"
                         " WHERE owner = 'old'")
        self.assertEqual(recovered.flush(), 0)
        self.assertEqual([b["request_id"] for b in recovered.api.created], ["rid-old"])
        self.assertEqual([(r["request_id"], r["owner"]) for r in self.outbox_rows()], [("rid-live", "live")])

    def test_B가_계속_안_받으면_남겨_두고_거절이면_그만둠(self):
        AlertOutbox(self.db).keep(PendingAlert("rid-1", "u_123", {"request_id": "rid-1", "severity": "high"}))
        AlertOutbox(self.db).keep(PendingAlert("rid-2", "u_123", {"request_id": "rid-2", "severity": "high"}))
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE), AlertResult(REJECTED)])
        recovered = RecoveredAlerts(AlertOutbox(self.db), api, clock=lambda: NOW)
        recovered.adopt()
        self.assertEqual(recovered.flush(), 1)
        self.assertEqual([r["request_id"] for r in self.outbox_rows()], ["rid-1"])

    def test_24시간이_지나면_버림(self):
        AlertOutbox(self.db).keep(PendingAlert("rid-1", "u_123", {"request_id": "rid-1"}))
        api = FakeAlertApi()
        later = dt.datetime.now(KST) + dt.timedelta(hours=25)
        recovered = RecoveredAlerts(AlertOutbox(self.db), api, clock=lambda: later)
        recovered.adopt()
        self.assertEqual(recovered.flush(), 0)
        self.assertEqual(api.created, [])
        self.assertEqual(self.outbox_rows(), [])

    def test_DB가_멈춰도_메모리에서_다시_보냄(self):
        api = FakeAlertApi(create=[AlertResult(UNAVAILABLE)])
        c = self.flow(api, AlertOutbox(BrokenDb()))
        with self.assertLogs("companion.safety.outbox", "WARNING"):
            said = c.handle(SCAM)
        self.assertTrue(said.startswith("잠깐만요"))
        self.assertEqual(c.flush(), 0)
        self.assertEqual(len(api.created), 2)
        self.assertEqual(api.created[1]["request_id"], "rid-1")


if __name__ == "__main__":
    unittest.main()
