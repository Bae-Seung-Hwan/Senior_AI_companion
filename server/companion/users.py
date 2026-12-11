"""B 사용자 정보 조회 클라이언트 (명세 7 `GET /users/{user_id}`). 처음에는 B mock(tools/mocks/user_mock.py, :8042).

대화(#21)는 호칭(`display_name`)과 연결된 보호자 관계(`guardians[].relation`)만 쓴다. 추천(#33)은 날씨 지역(`area_name`)을 쓴다.
대화를 시작할 때 조회하고 5분 동안 다시 묻지 않는다 (명세 7 "캐시"). 어르신이 기다리므로 2초만 기다리고 재시도하지 않으며,
실패하면 기본값("어르신")으로 대화를 이어 간다. 404면 None (대화를 막는 일은 명세 6 사용량 확인이 한다).
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass
from urllib.parse import quote

from .b_http import BClient, Unavailable
from .clock import KST

log = logging.getLogger(__name__)

LOOKUP_TIMEOUT = 2.0
CACHE_FOR = dt.timedelta(minutes=5)  # 임시 (명세 7)
# 조회가 실패하면 이 동안 기본값으로 답하고 다시 묻지 않는다. B 장애 때 대화마다 2초씩 기다리지 않게
RETRY_AFTER = dt.timedelta(minutes=1)


@dataclass(frozen=True)
class UserProfile:
    user_id: str
    display_name: str | None = None   # null이면 "어르신"
    guardian_relations: tuple[str, ...] = ()  # "딸", "아들" (없거나 적지 않았으면 빈 값)
    area_name: str | None = None      # 날씨용 시·구 ("서울 강남구"). 정하지 않았으면 None

    @property
    def call_name(self) -> str:
        return self.display_name or "어르신"

    @classmethod
    def from_api(cls, body: dict) -> UserProfile:
        name = body.get("display_name")
        relations = tuple(
            g["relation"] for g in body.get("guardians") or ()
            if isinstance(g, dict) and isinstance(g.get("relation"), str) and g["relation"].strip()
        )
        display_name = name.strip() if isinstance(name, str) and name.strip() else None
        area = body.get("area_name")
        area_name = area.strip() if isinstance(area, str) and area.strip() else None
        return cls(user_id=body.get("user_id") or "", display_name=display_name, guardian_relations=relations,
                   area_name=area_name)


class UserApi:
    def __init__(self, base_url: str, *, timeout: float = LOOKUP_TIMEOUT, clock=lambda: dt.datetime.now(KST),
                 sleep=time.sleep):
        self.http = BClient(base_url, timeout=timeout, retry_delays=(), sleep=sleep)
        self.clock = clock
        self._cache: dict[str, tuple[dt.datetime, UserProfile | None]] = {}  # user_id → (이때까지 씀, 값)

    def profile(self, user_id: str) -> UserProfile | None:
        """호칭 등. 실패하면 기본값(UserProfile(user_id)), 사용자가 없으면 None. 실패는 1분만 캐시한다."""
        now = self.clock()
        cached = self._cache.get(user_id)
        if cached is not None and now < cached[0]:
            return cached[1]
        try:
            resp = self.http.get(f"/users/{quote(user_id, safe='')}")
        except Unavailable:
            log.warning("사용자 정보 조회 실패, 기본 호칭으로 대화")
            return self._remember(user_id, UserProfile(user_id), now + RETRY_AFTER)
        if resp.ok and isinstance(resp.body, dict):
            found = UserProfile.from_api({"user_id": user_id, **resp.body})
        elif resp.status == 404 and resp.error_code == "USER_NOT_FOUND":
            found = None
        else:
            log.warning("사용자 정보 조회 거절 (HTTP %s %s), 기본 호칭으로 대화", resp.status, resp.error_code)
            return self._remember(user_id, UserProfile(user_id), now + RETRY_AFTER)
        return self._remember(user_id, found, now + CACHE_FOR)

    def _remember(self, user_id: str, profile: UserProfile | None, until: dt.datetime) -> UserProfile | None:
        self._cache[user_id] = (until, profile)
        return profile
