"""대화 기록 저장 (#21).

DB(#1, #3)가 정해지기 전이라 사용자·날짜마다 JSON 파일 하나에 남긴다. 형식은 하루 요약 배치(#29)가 읽는
하루치 대화 형식(samples/day_u_123.json, reports/models.py DayLog)과 같아서, 이 파일을 그대로 배치에 넣을 수 있다:

    python -m companion.reports.batch ../.conversations/u_123_2026-11-30.json

- 어르신이 한 말과 AI가 한 말을 모두 남긴다. AI 말에는 어느 기능이 답했는지(handled_by)를 붙인다
- 대화는 시작한 날짜의 파일에 들어간다 (자정을 넘겨도 나누지 않음)
- **대화 원문(민감정보)이라 저장소에 올리지 않는 폴더에 둔다** (.gitignore의 .conversations/). 로그에는 남기지 않는다
- 경로를 주지 않으면 메모리에만 둔다 (테스트)
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from pathlib import Path

log = logging.getLogger(__name__)

SENIOR = "senior"
AI = "ai"


class ConversationLog:
    def __init__(self, user_id: str, out_dir: Path | None = None):
        self.user_id = user_id
        self.out_dir = Path(out_dir) if out_dir else None
        self.lock = threading.Lock()
        self._days: dict[dt.date, dict] = {}       # 날짜 → 그날 파일 내용
        self._index: dict[str, dt.date] = {}       # conversation_id → 시작한 날짜

    def record(self, *, conversation_id: str, started_at: dt.datetime, speaker: str, text: str,
               at: dt.datetime, handled_by: str | None = None):
        with self.lock:
            day = self._index.get(conversation_id)
            if day is None:
                day = started_at.date()
                self._index[conversation_id] = day
            data = self._day(day)
            conv = next((c for c in data["conversations"] if c["conversation_id"] == conversation_id), None)
            if conv is None:
                conv = {"conversation_id": conversation_id,
                        "started_at": started_at.isoformat(timespec="seconds"), "turns": []}
                data["conversations"].append(conv)
            turn = {"speaker": speaker, "text": text, "at": at.isoformat(timespec="seconds")}
            if handled_by:
                turn["handled_by"] = handled_by
            conv["turns"].append(turn)
            self._save(day, data)

    def turns(self, conversation_id: str) -> list[tuple[str, str]]:
        """이 대화에서 오간 말 (말한 사람, 말) 순서대로."""
        with self.lock:
            day = self._index.get(conversation_id)
            if day is None:
                return []
            for c in self._day(day)["conversations"]:
                if c["conversation_id"] == conversation_id:
                    return [(t["speaker"], t["text"]) for t in c["turns"]]
            return []

    def earlier_today(self, conversation_id: str, today: dt.date, limit: int = 6) -> list[tuple[str, str]]:
        """오늘 앞선 대화들의 마지막 몇 마디 (맥락용). 지금 대화는 빼고."""
        with self.lock:
            lines = [(t["speaker"], t["text"])
                     for c in self._day(today)["conversations"] if c["conversation_id"] != conversation_id
                     for t in c["turns"]]
        return lines[-limit:] if limit else []

    def path(self, day: dt.date) -> Path | None:
        return self.out_dir / f"{self.user_id}_{day.isoformat()}.json" if self.out_dir else None

    def _day(self, day: dt.date) -> dict:
        if day not in self._days:
            self._days[day] = self._load(day)
            for c in self._days[day]["conversations"]:
                self._index.setdefault(c["conversation_id"], day)
        return self._days[day]

    def _load(self, day: dt.date) -> dict:
        empty = {"user_id": self.user_id, "date": day.isoformat(), "conversations": []}
        path = self.path(day)
        if path is None or not path.exists():
            return empty
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and isinstance(data.get("conversations"), list):
            return data
        # 지우지 않고 옆에 두고 새로 시작한다 (덮어쓰지 않게, 나중에 사람이 살펴볼 수 있게)
        log.warning("대화 기록 파일을 읽지 못함, 새 파일로 시작 (%s %s)", self.user_id, day)
        path.replace(path.with_suffix(".broken.json"))
        return empty

    def _save(self, day: dt.date, data: dict):
        path = self.path(day)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)  # 쓰다가 꺼져도 파일이 깨지지 않게
