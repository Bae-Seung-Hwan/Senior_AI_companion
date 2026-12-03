"""대화 하나의 관심사 모으기 → 대화가 끝나면 한 번 보내기 (명세 2 흐름).

대화 하나에 InterestCollector 하나 (TurnRouter가 만든다).

1. 대화 중에는 어르신의 말을 모으기만 한다 (hear). LLM·B를 부르지 않아서 대화를 느리게 하지 않는다.
   어르신에게 "기억해 둘게요"라고 말하지 않는다 (명세 2, 임시)
2. 대화가 끝나면(새 대화가 시작되거나, 10분 넘게 말이 없음) finish()가 한 번에 뽑아서 `POST /interests`로 보낸다
3. 뽑기나 보내기가 실패하면 **버린다** (명세 2 "B 장애 시"). 다음 대화에서 다시 나오면 그때 보낸다.
   대화 원문(original_text)을 오래 쌓아 두지 않기 위해서다. 보냈든 못 보냈든 모은 말은 지운다
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections import Counter

from .b_client import SAVED, USER_NOT_FOUND, InterestApi
from .extract import ExtractionError, Heard

log = logging.getLogger(__name__)

MAX_HEARD = 200  # 한 대화에서 모아 둘 말의 수 (아주 긴 대화에서 프롬프트가 끝없이 커지지 않게)


class InterestCollector:
    def __init__(self, *, user_id: str, conversation_id: str, extractor, api: InterestApi,
                 new_request_id=lambda: str(uuid.uuid4())):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.extractor = extractor
        self.api = api
        self.new_request_id = new_request_id
        self.heard: list[Heard] = []
        self.finished = False
        self._lock = threading.Lock()  # hear(말 처리)와 finish(뒤에서)가 다른 스레드에서 불림

    def hear(self, text: str, message_id: str | None = None) -> None:
        with self._lock:
            if not self.finished and len(self.heard) < MAX_HEARD:
                self.heard.append(Heard(text, message_id))

    def finish(self) -> str | None:
        """대화가 끝났을 때 한 번. 두 번째부터는 아무것도 하지 않는다. 결과 상태(보낸 것이 없으면 None)."""
        with self._lock:
            if self.finished:
                return None
            self.finished = True
            heard, self.heard = self.heard, []  # 원문을 들고 있지 않는다
        if not heard:
            return None
        try:
            interests = self.extractor.extract(heard)
        except ExtractionError:
            return None  # 이번 대화는 건너뜀
        if not interests:
            return None
        body = {
            "request_id": self.new_request_id(),
            "user_id": self.user_id,
            "interests": [i.to_request_item(self.conversation_id) for i in interests],
        }
        result = self.api.add(body)
        if result.status == SAVED:
            counts = Counter(r.get("status") for r in result.results if isinstance(r, dict))
            # 관심사 이름·원문은 남기지 않고 개수만
            log.info("관심사 반영 (%s): %s", self.conversation_id, dict(counts))
        elif result.status == USER_NOT_FOUND:
            log.error("관심사 반영: 사용자 없음 (%s)", self.user_id)
        else:
            log.warning("관심사 반영 실패 (%s), 버림 (다음 대화에서 다시 나오면 보냄)", result.status)
        return result.status
