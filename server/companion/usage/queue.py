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

from ..clock import KST, parse_aware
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
