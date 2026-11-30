"""오늘의 추천 2~3개를 만든다 (#33): 최근 대화 → 활동 → 근처 모임 (명세 5).

1. 최근 며칠 어르신이 한 말을 읽어 활동 2~3개를 떠올린다 (ideas.py, Claude)
2. 모임으로 할 수 있는 활동이면 B에 그 활동 이름으로 모임을 찾아 붙인다 (`hobby` 쿼리. **건강 상태는 넣지 않음**)
3. 3개가 안 되면 저장된 관심사(명세 2)에 맞는 모임으로 채운다 (`hobby` 없이 조회)
4. 건강 효과나 진단처럼 들리는 말이 있는 추천은 내보내지 않는다 (명세 5 "추천할 때 지킬 것")
5. 모임을 처음 추천할 때 돈 이야기 안내를 한 번 붙인다

- 추천만 한다. 참여 신청은 어르신이 앱 화면에서 직접 한다 (명세 5, 임시)
- B가 안 되면 모임 없이 활동만, B에 사용자가 없으면(404) 추천하지 않는다 (명세 5 "캐시와 B 장애 시")
- 모임은 캐시하지 않는다(자리 수가 바뀜). 활동은 어르신이 새로 말하기 전까지 다시 만들지 않는다 (LLM 호출을 아낌)
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from dataclasses import dataclass, replace

from ..chat.guard import banned_words
from ..clock import KST
from . import speech
from .b_client import FOUND, USER_NOT_FOUND, Meetup, MeetupApi
from .ideas import Idea, IdeaError

log = logging.getLogger(__name__)

MAX_RECOMMENDATIONS = 3
RECENT_DAYS = 3  # 임시: 최근 며칠의 대화를 볼지
INTEREST = "interest"  # kind: 대화가 아니라 저장된 관심사에 맞는 모임


@dataclass(frozen=True)
class Recommendation:
    activity: str
    kind: str                     # ideas.KINDS 또는 interest
    say: str                      # 활동을 권하는 말
    meetup: Meetup | None = None
    meetup_say: str | None = None  # 모임 안내 (B 응답으로 만든 문장)
    notice: str | None = None      # 돈 이야기 안내 (처음 한 번)

    @property
    def speech(self) -> str:
        """소리 내어 읽을 전체 문장."""
        return " ".join(p for p in (self.say, self.meetup_say, self.notice) if p)

    def to_dict(self) -> dict:
        return {"activity": self.activity, "kind": self.kind, "say": self.say,
                "meetup": self.meetup.to_dict() if self.meetup else None, "meetup_say": self.meetup_say,
                "notice": self.notice, "speech": self.speech}


class _NoUser(Exception):
    pass


class Recommender:
    def __init__(self, *, user_id: str, log, ideas, meetups: MeetupApi, clock=lambda: dt.datetime.now(KST)):
        """log: ConversationLog, ideas: ClaudeIdeaMaker(처럼 ideas(lines, today, weather)가 있는 것)."""
        self.user_id = user_id
        self.log = log
        self.idea_maker = ideas
        self.meetups = meetups
        self.clock = clock
        self._lock = threading.Lock()
        self._cached: tuple[tuple, list[Idea]] | None = None  # (입력, 활동)
        self._noticed = False

    def recommend(self, weather: str | None = None) -> list[Recommendation]:
        with self._lock:  # 같은 분의 추천을 동시에 만들지 않음 (LLM을 두 번 부르지 않게)
            now = self.clock().astimezone(KST)
            try:
                recs = self._build(now, weather)
            except _NoUser:
                log.error("추천: 사용자 없음 (%s)", self.user_id)
                return []
            if not self._noticed:
                for i, rec in enumerate(recs):
                    if rec.meetup is not None:
                        recs[i] = replace(rec, notice=speech.MONEY_NOTICE)
                        self._noticed = True
                        break
            return recs

    def _build(self, now: dt.datetime, weather: str | None) -> list[Recommendation]:
        today = now.date()
        recs: list[Recommendation] = []
        used: set[str] = set()
        activities: set[str] = set()  # 이미 권한 활동과 찾아본 모임 취미 (같은 취미를 두 번 권하지 않게)
        b_ok = True
        for idea in self._ideas(today, weather):
            # 화면에 보이고 읽히는 활동 이름과 말 모두 검사한다 (활동 이름도 "관절 체조"처럼 몸을 짚을 수 있음)
            problems = [w for text in (idea.activity, idea.say) for w in banned_words(text) + speech.health_claims(text)]
            if problems:
                # 걸린 낱말도 몸 상태("무릎")라 남기지 않고 개수만
                log.warning("추천 문장에 쓰지 않는 말이 %d개 있어 뺌", len(problems))
                continue
            hobby = idea.meetup_hobby
            if hobby and (banned_words(hobby) or speech.health_claims(hobby)):
                hobby = None  # 모임 검색 쿼리는 B 접근 기록에 남을 수 있어서 몸 상태가 섞이면 보내지 않음 (명세 5)
            activities.update(a for a in (idea.activity, hobby) if a)
            meetup = None
            if hobby and b_ok:
                found, b_ok = self._find(now, hobby=hobby, used=used, limit=1)
                meetup = found[0] if found else None
            recs.append(self._with_meetup(Recommendation(idea.activity, idea.kind, idea.say), meetup, today))
        if len(recs) < MAX_RECOMMENDATIONS and b_ok:
            # 대화에서 나온 활동이 모자라면 저장된 관심사에 맞는 모임으로 채운다
            found, _ = self._find(now, hobby=None, used=used, limit=MAX_RECOMMENDATIONS)
            for m in found:
                if len(recs) == MAX_RECOMMENDATIONS:
                    break
                if m.hobby not in activities:
                    activities.add(m.hobby)
                    recs.append(self._with_meetup(Recommendation(m.hobby, INTEREST, speech.interest_say(m)), m, today))
        return recs[:MAX_RECOMMENDATIONS]

    def _ideas(self, today: dt.date, weather: str | None) -> list[Idea]:
        lines = self.log.recent_senior(today, days=RECENT_DAYS)
        key = (today, weather, tuple(lines))
        if self._cached is not None and self._cached[0] == key:
            return self._cached[1]
        try:
            ideas = self.idea_maker.ideas(lines, today, weather)
        except IdeaError:
            return []  # 이번에는 모임만 (캐시하지 않아서 다음에 다시 만들어 봄)
        self._cached = (key, ideas)
        return ideas

    def _find(self, now: dt.datetime, *, hobby: str | None, used: set[str], limit: int) -> tuple[list[Meetup], bool]:
        """(아직 쓰지 않은 모임, B가 답했는지). B가 안 되면 이번 추천에서는 더 묻지 않는다 (2초씩 더 기다리지 않게)."""
        result = self.meetups.recommendations(self.user_id, hobby=hobby, limit=limit)
        if result.status == USER_NOT_FOUND:
            raise _NoUser
        if result.status != FOUND:
            return [], False
        # B도 1시간 뒤부터 주지만(명세 5), 이미 시작한 모임을 "있대요"라고 읽지 않게 A도 지금 시각과 견준다
        fresh = [m for m in result.meetups if m.meetup_id not in used and m.starts_at > now]
        used.update(m.meetup_id for m in fresh[:limit])
        return fresh[:limit], True

    @staticmethod
    def _with_meetup(rec: Recommendation, meetup: Meetup | None, today: dt.date) -> Recommendation:
        if meetup is None:
            return rec
        return replace(rec, meetup=meetup, meetup_say=speech.meetup_line(meetup, today))
