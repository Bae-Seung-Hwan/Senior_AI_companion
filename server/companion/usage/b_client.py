"""B 대화 사용량 API 클라이언트 (명세 6). 처음에는 B mock(tools/mocks/user_mock.py, http://127.0.0.1:8042)에 붙인다.

- 6-1 `GET /usage/{user_id}/today`: 어르신이 기다리므로 **2초만 기다리고 재시도하지 않는다.** 실패하면 대화를 허용한다
- 6-2 `POST /usage/conversations`: 대화 턴 안에서는 한 번만 짧게 보내 보고, 안 되면 큐(queue.py)에 넣어
  나중에 공통 규칙(1·3·10초 재시도)으로 같은 request_id를 다시 보낸다
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import quote

from ..b_http import RETRY_DELAYS, VOICE_TIMEOUT, BClient, Unavailable

CHECK_TIMEOUT = 2.0  # 명세 6 "B 장애 시": 6-1이 2초(임시) 안에 답이 없으면 대화 허용
RETRY_LATER = (408, 429)  # 4xx지만 잠깐의 거절 (시간 초과, 요청이 너무 많음)

ALLOWED = "allowed"
LIMITED = "limited"                 # allowed: false → 마무리
UNKNOWN = "unknown"                 # B가 실패·시간 초과 → 대화 허용 (명세 6 권장)
RECORDED = "recorded"               # 6-2 201 / 200(같은 request_id)
USER_NOT_FOUND = "user_not_found"   # 6-1·6-2 404 → 대화를 시작하지 않음
REJECTED = "rejected"               # 그 밖의 4xx (A 요청 버그일 가능성)
UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class UsageResult:
    status: str
    body: dict | None = None  # 명세 6-1 응답 (limit, used, remaining, allowed, resets_at)
    error_code: str | None = None

    @property
    def resets_at(self) -> str | None:
        return (self.body or {}).get("resets_at")


class UsageApi:
    def __init__(self, base_url: str, *, check_timeout: float = CHECK_TIMEOUT, record_timeout: float = VOICE_TIMEOUT,
                 timeout: float = 5.0, retry_delays=RETRY_DELAYS, sleep=time.sleep):
        self.check_http = BClient(base_url, timeout=check_timeout, retry_delays=(), sleep=sleep)
        self.quick_http = BClient(base_url, timeout=record_timeout, retry_delays=(), sleep=sleep)
        self.http = BClient(base_url, timeout=timeout, retry_delays=retry_delays, sleep=sleep)

    def today(self, user_id: str) -> UsageResult:
        """6-1. 실패·시간 초과면 UNKNOWN (재시도하지 않음)."""
        try:
            resp = self.check_http.get(f"/usage/{quote(user_id, safe='')}/today")
        except Unavailable:
            return UsageResult(UNKNOWN)
        if resp.ok:
            # A는 remaining으로 계산하지 않고 allowed만 본다 (명세 6-1)
            allowed = resp.body.get("allowed")
            if not isinstance(allowed, bool):
                return UsageResult(UNKNOWN, body=resp.body)  # 형식이 이상하면 장애처럼 보고 허용
            return UsageResult(ALLOWED if allowed else LIMITED, body=resp.body)
        if resp.status == 404 and resp.error_code == "USER_NOT_FOUND":
            return UsageResult(USER_NOT_FOUND, error_code=resp.error_code)
        return UsageResult(UNKNOWN, error_code=resp.error_code)

    def record(self, body: dict, *, quick: bool = False) -> UsageResult:
        """6-2. quick이면 대화 턴 안에서 한 번만 짧게 보내 본다."""
        http = self.quick_http if quick else self.http
        try:
            resp = http.post("/usage/conversations", body)
        except Unavailable:
            return UsageResult(UNAVAILABLE)
        if resp.ok:
            return UsageResult(RECORDED, body=resp.body)
        if resp.status == 404 and resp.error_code == "USER_NOT_FOUND":
            return UsageResult(USER_NOT_FOUND, error_code=resp.error_code)
        if resp.status in RETRY_LATER:
            return UsageResult(UNAVAILABLE, error_code=resp.error_code)  # 버리지 않고 큐에서 다시
        return UsageResult(REJECTED, error_code=resp.error_code)
