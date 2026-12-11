"""오늘 날씨를 Open-Meteo에서 받는다 (#32).

- 받는 것: 사용자 시·구 가운데 좌표의 **오늘(한국 시간) 하루 예보** 하나 (하늘, 최저·최고 기온, 비·눈 확률)
- 보내는 것: 좌표와 날짜뿐. 사용자 ID·지역 이름은 보내지 않는다
- 캐시: 같은 좌표·같은 날은 **하루에 한 번만** 받는다. 추천(recommend/engine.py)은 날씨 문장이 바뀌면 활동을
  다시 만들어서(Claude 호출), 낮 동안 예보가 1도 바뀔 때마다 다시 부르지 않게 한다. 실패는 10분만 기억한다
- 2초 안에 답이 없으면 재시도하지 않고 날씨 없이 추천한다 (홈 카드가 기다리지 않게)
- B 서버 키(B_SERVER_KEY)를 보내지 않으려고 b_http.BClient를 쓰지 않는다

Open-Meteo 무료 API는 **비상업 용도**만 된다 (https://open-meteo.com/en/terms). 이 프로젝트는 상업 서비스로 내지 않아서
무료 API를 쓴다. 데이터 출처 표시(CC BY 4.0)가 필요해서 날씨를 쓴 추천을 보여 주는 화면에 "날씨: Open-Meteo"를 적는다.
"""

from __future__ import annotations

import datetime as dt
import http.client
import json
import logging
import threading
import urllib.error
import urllib.request
from urllib.parse import urlencode

from ..clock import KST
from .areas import locate

log = logging.getLogger(__name__)

DEFAULT_URL = "https://api.open-meteo.com"
TIMEOUT = 2.0
RETRY_AFTER = dt.timedelta(minutes=10)
RAIN_SHOWN_FROM = 30  # 비·눈 확률이 이만큼 이상일 때만 말함 (%)

# WMO 날씨 코드 → 말 (https://open-meteo.com/en/docs "WMO Weather interpretation codes")
_SKY = (
    ((0,), "맑음"), ((1,), "대체로 맑음"), ((2,), "구름 조금"), ((3,), "흐림"), ((45, 48), "안개"),
    ((51, 53, 55, 56, 57), "이슬비"), ((61, 63, 65, 66, 67), "비"), ((71, 73, 75, 77), "눈"),
    ((80, 81, 82), "소나기"), ((85, 86), "눈"), ((95, 96, 99), "천둥 번개"),
)
SKY = {code: word for codes, word in _SKY for code in codes}


def _degrees(value: float) -> str:
    n = round(value)
    return f"영하 {-n}도" if n < 0 else f"{n}도"


def describe(code: int, low: float, high: float, rain: int | None) -> str | None:
    """"흐림, 최저 영하 3도·최고 5도, 비나 눈 올 확률 60%". 모르는 날씨 코드면 None."""
    sky = SKY.get(code)
    if sky is None:
        return None
    text = f"{sky}, 최저 {_degrees(low)}·최고 {_degrees(high)}"
    if rain is not None and rain >= RAIN_SHOWN_FROM:
        text += f", 비나 눈 올 확률 {rain}%"
    return text


def _http_get(url: str, timeout: float) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "senior-ai-companion", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class WeatherApi:
    def __init__(self, base_url: str = DEFAULT_URL, *, timeout: float = TIMEOUT,
                 clock=lambda: dt.datetime.now(KST), get=_http_get):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.clock = clock
        self.get = get
        self._lock = threading.Lock()
        # (위도, 경도, 날짜) → 문장. 실패는 (None, 다시 물을 시각)
        self._cache: dict[tuple, str | tuple[None, dt.datetime]] = {}

    def today(self, area_name: str | None) -> str | None:
        """그 시·구의 오늘 날씨 한 줄. 지역을 모르거나 받지 못하면 None (날씨 없이 추천)."""
        where = locate(area_name)
        if where is None:
            if area_name:
                log.info("날씨: 표에 없는 지역이라 날씨 없이")  # 지역 이름도 사용자 정보라 남기지 않음
            return None
        now = self.clock().astimezone(KST)
        key = (*where, now.date())
        with self._lock:
            cached = self._cache.get(key)
            if isinstance(cached, str):
                return cached
            if cached is not None and now < cached[1]:
                return None
        text = self._fetch(where, now.date())
        with self._lock:
            self._cache = {k: v for k, v in self._cache.items() if k[2] == now.date()}  # 지난 날은 버림
            self._cache[key] = text if text is not None else (None, now + RETRY_AFTER)
        return text

    def _fetch(self, where: tuple[float, float], day: dt.date) -> str | None:
        query = urlencode({
            "latitude": where[0], "longitude": where[1], "timezone": "Asia/Seoul",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "start_date": day.isoformat(), "end_date": day.isoformat(),
        })
        try:
            body = self.get(f"{self.base_url}/v1/forecast?{query}", self.timeout)
            daily = body["daily"]
            if daily["time"] != [day.isoformat()]:
                raise ValueError("다른 날짜")
            rain = daily.get("precipitation_probability_max", [None])[0]
            text = describe(int(daily["weather_code"][0]), float(daily["temperature_2m_min"][0]),
                            float(daily["temperature_2m_max"][0]), int(rain) if rain is not None else None)
        except (OSError, urllib.error.URLError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError) as e:
            log.warning("날씨를 받지 못함 (%s), 날씨 없이 추천", type(e).__name__)
            return None
        if text is None:
            log.warning("날씨: 모르는 날씨 코드라 날씨 없이")
        return text
