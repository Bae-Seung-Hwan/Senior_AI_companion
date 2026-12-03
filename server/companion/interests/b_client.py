"""B 관심사 API 클라이언트 (명세 2 `POST /interests`).

처음에는 B mock(tools/mocks/meetup_mock.py, http://127.0.0.1:8057)에 붙인다. 대화가 끝난 뒤 뒤에서 보내므로
공통 규칙대로 기다리고 재시도한다 (1초, 3초, 10초).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from ..b_http import RETRY_DELAYS, RETRY_LATER, BClient, Unavailable

log = logging.getLogger(__name__)

SAVED = "saved"                    # 200 (항목별 결과는 results)
USER_NOT_FOUND = "user_not_found"  # 404
REJECTED = "rejected"              # 그 밖의 4xx (A 요청 버그일 가능성)
UNAVAILABLE = "unavailable"        # 재시도를 다 해도 5xx·시간 초과, 408·429

# results[].status (명세 2 "항목별 결과")
ADDED = "added"
ALREADY_EXISTS = "already_exists"
RECENTLY_REMOVED = "recently_removed"


@dataclass(frozen=True)
class InterestResult:
    status: str
    results: list = field(default_factory=list)  # [{"name", "status"}]
    error_code: str | None = None


class InterestApi:
    def __init__(self, base_url: str, *, timeout: float = 5.0, retry_delays=RETRY_DELAYS, sleep=time.sleep):
        self.http = BClient(base_url, timeout=timeout, retry_delays=retry_delays, sleep=sleep)

    def add(self, body: dict) -> InterestResult:
        """관심사 반영. body의 request_id는 재시도 내내 같은 값이어야 한다."""
        try:
            resp = self.http.post("/interests", body)
        except Unavailable:
            return InterestResult(UNAVAILABLE)
        if resp.ok:
            results = resp.body.get("results")
            return InterestResult(SAVED, results=results if isinstance(results, list) else [])
        code = resp.error_code
        if resp.status == 404 and code == "USER_NOT_FOUND":
            return InterestResult(USER_NOT_FOUND, error_code=code)
        if resp.status in RETRY_LATER:
            return InterestResult(UNAVAILABLE, error_code=code)
        # INVALID_INTEREST_NAME·TOO_MANY_INTERESTS 등. A가 검사하므로 오면 A 버그일 가능성 (원문은 남기지 않음)
        log.warning("관심사 반영 거절: HTTP %d %s", resp.status, code)
        return InterestResult(REJECTED, error_code=code)
