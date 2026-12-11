"""날씨용 시·구 → 위경도 표를 만든다 (#32). 결과: server/companion/weather/areas.json

A는 사용자 지역을 명세 7 `area_name`("서울 강남구", "경기 성남시 분당구", "세종")으로만 받는다. 날씨 API(Open-Meteo)는
위경도를 받는데, Open-Meteo 지오코딩은 한국 시·구 이름을 거의 못 찾아서(강남구·분당구·해운대구 모두 없음) 표를 미리 만든다.

재료: 통계청 2018 시·군·구 경계 (https://github.com/southkorea/southkorea-maps, kostat/2018). 경계의 넓이 가운데를
시·구 위치로 쓴다. 날씨는 수 km 단위라 이 정도면 충분하다. 실행할 때 내려받지 않고, 내려받은 파일을 인자로 준다.

    curl -sLO https://cdn.jsdelivr.net/gh/southkorea/southkorea-maps@master/kostat/2018/json/skorea-municipalities-2018-geo.json
    python tools/weather/build_areas.py skorea-municipalities-2018-geo.json

2018 뒤에 바뀐 행정구역은 아래 CHANGES에 손으로 적는다.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "server" / "companion" / "weather" / "areas.json"

# 통계청 코드 앞 두 자리 → area_name 첫 마디 (B profile.area_name: 행정동 이름의 시·도 줄임말)
SIDO = {
    "11": "서울", "21": "부산", "22": "대구", "23": "인천", "24": "광주", "25": "대전", "26": "울산", "29": "세종",
    "31": "경기", "32": "강원", "33": "충북", "34": "충남", "35": "전북", "36": "전남", "37": "경북", "38": "경남",
    "39": "제주",
}

# 2018 뒤 바뀐 것: 새 이름 → 같은 곳으로 볼 2018 이름
CHANGES = {
    "인천 미추홀구": "인천 남구",    # 2018-07 이름 바뀜
    "대구 군위군": "경북 군위군",    # 2023-07 대구 편입
    # 2026-07 인천 행정체제 개편. 영종구는 옛 중구의 섬(영종·용유), 제물포구는 옛 중구 내륙 + 동구
    "인천 영종구": "인천 중구",
    "인천 제물포구": "인천 동구",
    # 검단구는 옛 서구 북쪽이라 서구 가운데보다 북쪽이지만 날씨 차이는 작아서 서구로 둔다
    "인천 검단구": "인천 서구",
}

_CITY_GU = re.compile(r"(.+시)(.+구)")  # "성남시분당구" → 성남시 + 분당구


def _ring_centroid(ring: list) -> tuple[float, float, float]:
    """(넓이, 경도 가운데, 위도 가운데). 좁은 범위라 경위도를 평면으로 본다."""
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        cross = x1 * y2 - x2 * y1
        a += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    a /= 2
    if a == 0:
        return 0.0, ring[0][0], ring[0][1]
    return abs(a), cx / (6 * a), cy / (6 * a)


def _parts(geometry: dict) -> list[tuple[float, float, float]]:
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    return [_ring_centroid([p[:2] for p in poly[0]]) for poly in polys]  # 바깥 고리만 (구멍은 거의 없음)


def _merge(parts: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    total = sum(a for a, _, _ in parts)
    return (total, sum(a * x for a, x, _ in parts) / total, sum(a * y for a, _, y in parts) / total)


def build(geojson: dict) -> dict[str, dict]:
    groups: dict[str, list] = {}  # area_name → 넓이·가운데 조각들
    for f in geojson["features"]:
        code, name = f["properties"]["code"], f["properties"]["name"]
        sido = SIDO[code[:2]]
        parts = _parts(f["geometry"])
        m = _CITY_GU.fullmatch(name)
        keys = [sido]
        if m:  # 일반구: "경기 성남시 분당구"와 "경기 성남시" 둘 다
            keys += [f"{sido} {m[1]}", f"{sido} {m[1]} {m[2]}"]
        elif code[:2] != "29":  # 세종은 시·도 하나뿐
            keys.append(f"{sido} {name}")
        for key in keys:
            groups.setdefault(key, []).extend(parts)
    areas = {}
    for key, parts in groups.items():
        _, lon, lat = _merge(parts)
        areas[key] = {"lat": round(lat, 3), "lon": round(lon, 3)}
    for new, old in CHANGES.items():
        areas[new] = areas[old]
    return dict(sorted(areas.items()))


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    geojson = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    areas = build(geojson)
    OUT.write_text(json.dumps(areas, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(f"{OUT}: {len(areas)}곳")
    return 0


if __name__ == "__main__":
    sys.exit(main())
