"""보내지 못한 대화 기록(명세 6-2)을 모아 두는 A 서버 큐.

명세 6 "B 장애 시": 6-2가 실패하면 **앱이 아니라 A 서버 큐**에 두었다가 B가 살아나면 같은 request_id로 다시
보낸다 (24시간 안, 임시). 서버를 껐다 켜도 남도록 파일에 저장한다 (경로를 주지 않으면 메모리에만).
본문에는 대화 원문이 없다 (request_id, user_id, conversation_id, started_at).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from pathlib import Path

from psycopg.types.json import Jsonb

from ..clock import KST, parse_aware
from ..db import clean_json
from .b_client import RECORDED, REJECTED, USER_NOT_FOUND, UsageApi

log = logging.getLogger(__name__)

MAX_AGE = dt.timedelta(hours=24)  # 임시 (명세 6)
_DONE = (RECORDED, USER_NOT_FOUND, REJECTED)  # 다시 보내도 결과가 같거나 이미 됨


class RecordQueue:
    def __init__(self, path: Path | None = None, *, clock=lambda: dt.datetime.now(KST)):
        self.path = Path(path) if path else None
        self.clock = clock
        self.lock = threading.Lock()
        self.items: list[dict] = self._load()

    def _load(self) -> list[dict]:
        if self.path is None or not self.path.exists():
            return []
        try:
            items = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("대화 기록 큐 파일을 읽지 못함, 비우고 시작")
            return []
        if not isinstance(items, list):
            return []
        return [i for i in items if isinstance(i, dict) and isinstance(i.get("body"), dict) and _queued_at(i)]

    def _save(self):
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)  # 쓰다가 꺼져도 파일이 깨지지 않게

    def add(self, body: dict):
        with self.lock:
            if any(i["body"].get("request_id") == body.get("request_id") for i in self.items):
                return
            self.items.append({"body": body, "queued_at": self.clock().isoformat(timespec="seconds")})
            try:
                self._save()
            except OSError as e:  # 저장 못 해도 대화는 이어 간다 (메모리에는 남음)
                log.warning("대화 기록 큐 파일을 저장하지 못함: %s", type(e).__name__)

    def __len__(self) -> int:
        with self.lock:
            return len(self.items)

    def flush(self, api: UsageApi) -> int:
        """공통 규칙(재시도 포함)으로 다시 보낸다. 남은 개수를 돌려준다. 백그라운드에서 부른다."""
        with self.lock:
            pending = list(self.items)
        keep = []
        now = self.clock()
        for item in pending:
            if now - _queued_at(item) > MAX_AGE:
                log.warning("대화 기록을 24시간 동안 못 보내서 버림 (%s)", item["body"].get("conversation_id"))
                continue
            result = api.record(item["body"])
            if result.status in _DONE:
                if result.status != RECORDED:
                    log.warning("대화 기록이 거절되어 다시 보내지 않음 (%s)", result.status)
                continue
            keep.append(item)
        with self.lock:
            sent = {i["body"].get("request_id") for i in pending} - {i["body"].get("request_id") for i in keep}
            self.items = [i for i in self.items if i["body"].get("request_id") not in sent]
            try:
                self._save()
            except OSError as e:
                log.warning("대화 기록 큐 파일을 저장하지 못함: %s", type(e).__name__)
            return len(self.items)


def _queued_at(item: dict) -> dt.datetime | None:
    """큐에 넣은 시각. 파일이 손상되어 읽을 수 없으면 None (그 항목은 버림)."""
    return parse_aware(item.get("queued_at"))


class DbRecordQueue:
    """RecordQueue와 같은 일을 DB(`companion.usage_queue`)에 한다 (#18, companion/db.py). 어르신 한 분 몫.

    서버를 다시 켜거나 다시 배포해도 남는다 (Render는 디스크를 지움). **DB에 든 것은 PendingRecords가 서버 전체에서
    30초마다 보낸다**: 어르신 세션은 그분이 다시 말해야 생기므로, 세션에서 보내면 재배포 전에 쌓인 기록이 그분이 다시
    말할 때까지 B에 가지 않는다 (#98 B 리뷰). 이 큐의 flush()는 DB에 넣지 못해 메모리에 둔 것만 맡는다.
    """

    def __init__(self, db, user_id: str, *, clock=lambda: dt.datetime.now(KST)):
        self.db = db
        self.user_id = user_id
        self.clock = clock
        self.lock = threading.Lock()
        self.unsaved: list[dict] = []  # DB에 넣지 못한 것 (메모리에만)

    def add(self, body: dict):
        item = {"body": body, "queued_at": self.clock()}
        if not _insert(self.db, self.user_id, item):
            with self.lock:
                if all(i["body"].get("request_id") != body.get("request_id") for i in self.unsaved):
                    self.unsaved.append(item)

    def __len__(self) -> int:
        with self.lock:
            unsaved = len(self.unsaved)
        try:
            with self.db.connection() as conn:
                row = conn.execute("SELECT count(*) AS n FROM companion.usage_queue WHERE user_id = %s",
                                   (self.user_id,)).fetchone()
            return row["n"] + unsaved
        except Exception as e:  # noqa: BLE001
            log.warning("대화 기록 큐를 DB에서 세지 못함: %s", type(e).__name__)
            return unsaved

    def flush(self, api: UsageApi) -> int:
        """메모리에 둔 것을 DB로 옮긴다 (그다음은 PendingRecords가 보냄). DB가 아직 멈췄으면 여기서 바로 보낸다.
        메모리에 남은 수."""
        with self.lock:
            unsaved, self.unsaved = self.unsaved, []
        keep = []
        now = self.clock()
        for item in unsaved:
            if _insert(self.db, self.user_id, item):
                continue
            if _send(api, item, now):
                continue
            keep.append(item)
        with self.lock:
            self.unsaved = keep + self.unsaved
            return len(self.unsaved)


class PendingRecords:
    """DB 큐(`companion.usage_queue`)에 든 6-2를 어르신과 상관없이 모두 보낸다. 서버의 30초 주기가 부른다.

    배포 중 두 서버가 같은 줄을 함께 보내도 같은 request_id라 B에는 한 번 기록된다 (명세 6-2).
    """

    BATCH = 200  # 한 차례에 보내는 최대 수 (나머지는 다음 차례)

    def __init__(self, db, api: UsageApi, *, clock=lambda: dt.datetime.now(KST)):
        self.db = db
        self.api = api
        self.clock = clock

    def flush(self) -> int:
        """보내고, 아직 못 보낸 수 (이번에 본 것 중)."""
        try:
            with self.db.connection() as conn:
                rows = conn.execute(
                    "SELECT request_id, user_id, body, queued_at FROM companion.usage_queue"
                    " ORDER BY queued_at LIMIT %s", (self.BATCH,),
                ).fetchall()
        except Exception as e:  # noqa: BLE001
            log.warning("대화 기록 큐를 DB에서 읽지 못함: %s", type(e).__name__)
            return 0
        now = self.clock()
        left = 0
        for row in rows:
            if _send(self.api, row, now):
                _forget(self.db, row["request_id"])
            else:
                left += 1
        return left


def _send(api: UsageApi, item: dict, now: dt.datetime) -> bool:
    """보냈거나 다시 보내도 소용없으면(거절·24시간 지남) True."""
    if now - item["queued_at"] > MAX_AGE:
        log.warning("대화 기록을 24시간 동안 못 보내서 버림 (%s)", item["body"].get("conversation_id"))
        return True
    result = api.record(item["body"])
    if result.status in _DONE:
        if result.status != RECORDED:
            log.warning("대화 기록이 거절되어 다시 보내지 않음 (%s)", result.status)
        return True
    return False


def _insert(db, user_id: str, item: dict) -> bool:
    try:
        with db.connection() as conn:
            conn.execute(
                "INSERT INTO companion.usage_queue (request_id, user_id, body, queued_at)"
                " VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (item["body"].get("request_id"), user_id, Jsonb(clean_json(item["body"])), item["queued_at"]),
            )
        return True
    except Exception as e:  # noqa: BLE001 - 저장 못 해도 대화는 이어 간다 (메모리에는 남음)
        log.warning("대화 기록 큐를 DB에 저장하지 못함: %s", type(e).__name__)
        return False


def _forget(db, request_id) -> None:
    try:
        with db.connection() as conn:
            conn.execute("DELETE FROM companion.usage_queue WHERE request_id = %s", (request_id,))
    except Exception as e:  # noqa: BLE001 - 남아 있으면 다음에 같은 request_id로 또 보냄 (B가 같은 결과를 줌)
        log.warning("보낸 대화 기록을 DB 큐에서 지우지 못함: %s", type(e).__name__)
