"""명세 7 `area_name`(시·구) → 위경도.

표(areas.json)는 tools/weather/build_areas.py가 통계청 시·군·구 경계로 만든다. 사용자 정확한 위치는 쓰지 않고
시·구의 가운데만 쓴다 (날씨 API에 가는 것도 이 좌표뿐).

표에 없으면 뒤에서부터 한 마디씩 떼어 찾는다: "경기 화성시 동탄구"(표에 없음) → "경기 화성시" → "경기".
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

_FILE = Path(__file__).with_name("areas.json")

# area_name 첫 마디가 줄임말이 아닐 때 (B는 줄임말을 쓰지만 행정동 이름을 어디서 받느냐에 따라 다를 수 있음)
_SIDO = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
    "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
    "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전북특별자치도": "전북",
    "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주도": "제주", "제주특별자치도": "제주",
}


@cache
def _areas() -> dict[str, tuple[float, float]]:
    raw = json.loads(_FILE.read_text(encoding="utf-8"))
    return {k: (v["lat"], v["lon"]) for k, v in raw.items()}


def locate(area_name: str | None) -> tuple[float, float] | None:
    """(위도, 경도). 시·도도 모르면 None."""
    words = (area_name or "").split()
    if not words:
        return None
    words[0] = _SIDO.get(words[0], words[0])
    areas = _areas()
    for n in range(len(words), 0, -1):
        found = areas.get(" ".join(words[:n]))
        if found is not None:
            return found
    return None
