"""B 모임 목록 API 클라이언트 (명세 5 `GET /meetups/recommendations`).

처음에는 B mock(tools/mocks/meetup_mock.py, http://127.0.0.1:8057)에 붙인다.
명세 5 "캐시와 B 장애 시": 2초(임시) 안에 답이 없으면 재시도하지 않고 모임 없이 활동만 추천한다. 자리 수가 바뀌므로
캐시하지 않는다.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

from ..b_http import BClient, Unavailable
from ..clock import parse_aware

log = logging.getLogger(__name__)

LOOKUP_TIMEOUT = 2.0  # 명세 5 (임시)

FOUND = "found"                    # 200 (모임이 없어도 found, empty_reason에 이유)
USER_NOT_FOUND = "user_not_found"  # 404 → 추천하지 않음
UNAVAILABLE = "unavailable"        # 실패·시간 초과·그 밖의 거절 → 모임 없이 활동만

_MEETUP_ID = re.compile(r"mt_[A-Za-z0-9_-]{1,64}")  # fullmatch로 검사 (끝의 줄바꿈을 받지 않게)


@dataclass(frozen=True)
class Meetup:
    meetup_id: str
    title: str
    hobby: str
    place_name: str      # 공공장소 이름 (주소·좌표는 B가 주지 않음)
    region_name: str
    starts_at: dt.datetime
    capacity: int
    joined_count: int

    @property
    def seats_left(self) -> int:
        return self.capacity - self.joined_count

    @classmethod
    def from_api(cls, raw) -> Meetup | None:
        """명세 5 meetups[] 하나. 소리 내어 읽을 값이 하나라도 이상하면 쓰지 않는다 (틀린 시각·장소를 말하지 않게)."""
        if not isinstance(raw, dict):
            return None
        texts = [raw.get(k) for k in ("meetup_id", "title", "hobby", "place_name", "region_name")]
        if not all(isinstance(t, str) and t.strip() for t in texts) or not _MEETUP_ID.fullmatch(raw["meetup_id"]):
            return None
        starts_at = parse_aware(raw.get("starts_at"))
        capacity, joined = raw.get("capacity"), raw.get("joined_count")
        if starts_at is None or not all(isinstance(n, int) and not isinstance(n, bool) for n in (capacity, joined)):
            return None
        if not 0 <= joined < capacity:
            return None  # 명세 5: 항상 joined_count < capacity
        return cls(raw["meetup_id"], raw["title"].strip(), raw["hobby"].strip(), raw["place_name"].strip(),
                   raw["region_name"].strip(), starts_at, capacity, joined)

    def to_dict(self) -> dict:
        return {"meetup_id": self.meetup_id, "title": self.title, "hobby": self.hobby, "place_name": self.place_name,
                "region_name": self.region_name, "starts_at": self.starts_at.isoformat(timespec="seconds"),
                "capacity": self.capacity, "joined_count": self.joined_count}


@dataclass(frozen=True)
class MeetupResult:
    status: str
    meetups: list[Meetup] = field(default_factory=list)
    empty_reason: str | None = None  # no_region / no_interest / no_match


class MeetupApi:
    def __init__(self, base_url: str, *, timeout: float = LOOKUP_TIMEOUT, sleep=time.sleep):
        self.http = BClient(base_url, timeout=timeout, retry_delays=(), sleep=sleep)

    def recommendations(self, user_id: str, *, hobby: str | None = None, limit: int = 3) -> MeetupResult:
        """hobby: 대화에서 나온 활동 이름. **건강 상태는 넣지 않는다** (쿼리는 서버 접근 기록에 남을 수 있음, 명세 5)."""
        query = {"user_id": user_id, "limit": limit}
        if hobby:
            query["hobby"] = hobby
        try:
            resp = self.http.get(f"/meetups/recommendations?{urlencode(query)}")
        except Unavailable:
            log.warning("모임 목록 조회 실패, 모임 없이 추천")
            return MeetupResult(UNAVAILABLE)
        if resp.ok:
            raw = resp.body.get("meetups")
            meetups = [m for m in (Meetup.from_api(r) for r in raw) if m is not None] if isinstance(raw, list) else []
            reason = resp.body.get("empty_reason")
            return MeetupResult(FOUND, meetups, reason if isinstance(reason, str) else None)
        if resp.status == 404 and resp.error_code == "USER_NOT_FOUND":
            return MeetupResult(USER_NOT_FOUND)
        log.warning("모임 목록 조회 거절 (HTTP %d %s), 모임 없이 추천", resp.status, resp.error_code)
        return MeetupResult(UNAVAILABLE)
