"""추천에 붙여 들려 드릴 모임 안내 (TTS로 읽힘). 모임의 사실(날짜·시각·장소·자리)은 B 응답 그대로 쓴다."""

from __future__ import annotations

import datetime as dt
import re

from ..clock import KST
from ..todos.speech import date_phrase, time_phrase
from .b_client import Meetup

# 명세 5 "추천할 때 지킬 것": 모임을 처음 추천할 때 한 번 (임시)
MONEY_NOTICE = "모임에서 돈을 빌려 달라거나 투자하라는 사람이 있으면 바로 알려 주세요."

# 건강 효과·몸에 미치는 영향을 말하는 표현 (명세 5 "건강 효과를 말하지 않습니다"). 있으면 그 추천은 내보내지 않는다.
# 몸의 부위도 넣는다: "무릎에 부담이 덜해요"처럼 효과를 말하는 문장은 대개 부위를 짚는다 (프롬프트도 금지).
# "좋아지다"·"낫다"는 넣지 않는다: "기분이 좋아지실 거예요", "이게 낫겠어요"처럼 흔히 쓰고, 몸에 대한 말이면 부위에서 걸린다
_HEALTH_CLAIM = re.compile(
    r"치료|효과|효능|회복|예방|완화|통증|부담이 덜|무리가 덜|건강해지|건강해져"
    r"|무릎|허리|관절|어깨|발목|손목|척추|혈압|혈당|심장|근력|체력"
)


def health_claims(text: str) -> list[str]:
    return _HEALTH_CLAIM.findall(text)


def meetup_line(meetup: Meetup, today: dt.date) -> str:
    """'토요일 오전 9시에 역삼1동 주민센터 앞에서 "토요일 아침 뒷산 걷기" 모임이 있대요. 자리가 3개 남았어요.'"""
    at = meetup.starts_at.astimezone(KST)
    return (f"{date_phrase(at.date(), today)} {time_phrase(at.time())}에 {meetup.place_name}에서 "
            f"'{meetup.title}' 모임이 있대요. 자리가 {meetup.seats_left}개 남았어요.")


def interest_say(meetup: Meetup) -> str:
    """대화에서 활동이 나오지 않았지만 저장된 관심사(명세 2)에 맞는 모임이 있을 때의 앞말."""
    return f"좋아하시는 {meetup.hobby} 모임이 근처에 있어요."
