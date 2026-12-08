"""B API 공통 HTTP 호출 (연결 지점 명세 "공통 규칙").

- 5xx·시간 초과·연결 실패는 **같은 본문(같은 request_id)** 으로 재시도한다 (기본 1초, 3초, 10초 간격)
- 4xx는 재시도하지 않고 에러 코드를 돌려준다
- 대화 원문 같은 민감정보가 섞일 수 있어서 요청·응답 본문은 로그에 남기지 않는다
- 서버끼리만 아는 키(환경 변수 B_SERVER_KEY)가 있으면 `Authorization: Bearer …`로 보낸다 (docs/tech-stack.md 2장).
  B는 배포 환경에서 이 키가 없거나 틀리면 401로 거절한다. mock은 키를 보지 않는다

표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

log = logging.getLogger(__name__)

RETRY_DELAYS = (1, 3, 10)  # 공통 규칙
# 서버 키가 없거나 틀림. 설정을 고치면 받으므로 요청이 틀린 것으로 보지 않는다.
# 403은 넣지 않는다: B는 403을 NOT_SENIOR(보호자 user_id 등)에 쓰고, 이건 다시 보내도 영영 안 되는 거절이다
AUTH_REJECTED = (401,)
# 4xx지만 잠깐의 거절 (시간 초과, 요청이 너무 많음, 서버 키 설정 문제). 버리지 않고 나중에 같은 request_id로
# 다시 보낸다. 특히 긴급 알림이 키 설정 실수 하나로 영영 안 가는 일이 없게 한다
RETRY_LATER = (*AUTH_REJECTED, 408, 429)
# 대화 턴 안에서 부를 때 (할 일 등록, 긴급 알림): 어르신이 기다리므로 3초 × 2번 + 1초 ≈ 최대 7초
VOICE_TIMEOUT = 3.0
VOICE_RETRY_DELAYS = (1,)


@dataclass(frozen=True)
class Response:
    status: int
    body: dict  # 2xx면 응답 본문, 4xx면 {"error": {...}} (형식이 이상하면 {})

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def error(self) -> dict:
        err = self.body.get("error") if not self.ok else None
        return err if isinstance(err, dict) else {}

    @property
    def error_code(self) -> str | None:
        return self.error.get("code")


class Unavailable(Exception):
    """재시도를 다 해도 5xx·시간 초과·연결 실패."""


class _Retryable(Exception):
    pass


class BClient:
    def __init__(self, base_url: str, *, timeout: float = 5.0, retry_delays=RETRY_DELAYS, sleep=time.sleep,
                 server_key: str | None = None):
        """server_key: None이면 환경 변수 B_SERVER_KEY (없으면 보내지 않음)."""
        self.base_url = base_url.rstrip("/")
        self.server_key = server_key if server_key is not None else os.environ.get("B_SERVER_KEY") or None
        self.timeout = timeout
        self.retry_delays = tuple(retry_delays)
        self.sleep = sleep

    def post(self, path: str, body: dict) -> Response:
        """JSON POST. 재시도를 다 해도 안 되면 Unavailable."""
        return self._send("POST", path, body)

    def patch(self, path: str, body: dict) -> Response:
        """JSON PATCH (명세 4-2). 본문에 request_id가 있어서 다시 보내도 안전하다."""
        return self._send("PATCH", path, body)

    def get(self, path: str) -> Response:
        """JSON GET (명세 6-1, 7). 재시도 간격은 만들 때 정한 대로 (6-1은 재시도하지 않음)."""
        return self._send("GET", path, None)

    def _send(self, method: str, path: str, body: dict | None) -> Response:
        for attempt in range(len(self.retry_delays) + 1):
            if attempt:
                self.sleep(self.retry_delays[attempt - 1])
            try:
                return self._send_once(method, path, body)
            except _Retryable as e:
                log.warning("B %s 재시도 대상 (%d번째 시도): %s", path, attempt + 1, e)
        raise Unavailable(path)

    def _send_once(self, method: str, path: str, body: dict | None) -> Response:
        headers = {} if body is None else {"Content-Type": "application/json; charset=utf-8"}
        if self.server_key:
            headers["Authorization"] = f"Bearer {self.server_key}"
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8"),
            method=method,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                if not isinstance(payload, dict):  # 같은 request_id라 다시 보내도 안전
                    raise _Retryable("응답이 JSON 객체가 아님")
                return Response(resp.status, payload)
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                raise _Retryable(f"HTTP {e.code}") from None
            response = Response(e.code, _read_error_body(e))
            if e.code in AUTH_REJECTED:  # 설정 문제라 사람이 봐야 함. 키 값은 남기지 않음
                log.error("B %s 인증 거절: HTTP %d %s (B_SERVER_KEY %s)", path, e.code, response.error_code,
                          "있음, 값 확인 필요" if self.server_key else "없음")
            else:
                log.info("B %s 거절: HTTP %d %s", path, e.code, response.error_code)  # message·원문은 남기지 않음
            return response
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise _Retryable(type(e).__name__) from None
        except ValueError:  # 2xx인데 JSON이 아님. 같은 request_id라 다시 보내도 안전
            raise _Retryable("응답이 JSON이 아님") from None


def _read_error_body(e: urllib.error.HTTPError) -> dict:
    try:
        body = json.loads(e.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return body if isinstance(body, dict) else {}
