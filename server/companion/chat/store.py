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

from ..clock import KST
from ..db import clean_text

log = logging.getLogger(__name__)


class _Unreadable(Exception):
    """파일을 지금 읽을 수 없음 (다른 프로그램이 잠금 등). 그 파일은 건드리지 않는다."""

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
        """한 마디를 남긴다. 파일을 읽거나 쓸 수 없으면 경고만 남기고 대화는 계속한다."""
        with self.lock:
            day = self._index.get(conversation_id, started_at.date())
            try:
                data = self._day(day)
            except _Unreadable:
                return  # 덮어쓰면 그날 기록이 사라지므로 이번 말은 남기지 않음 (다음 말에서 다시 읽어 봄)
            self._index[conversation_id] = day
            conv = next((c for c in data["conversations"] if c["conversation_id"] == conversation_id), None)
            if conv is None:
                conv = {"conversation_id": conversation_id,
                        "started_at": started_at.isoformat(timespec="seconds"), "turns": []}
                data["conversations"].append(conv)
            turn = {"speaker": speaker, "text": text, "at": at.isoformat(timespec="seconds")}
            if handled_by:
                turn["handled_by"] = handled_by
            conv["turns"].append(turn)
            try:
                self._save(day, data)
            except OSError as e:
                log.warning("대화 기록을 저장하지 못함 (%s %s): %s", self.user_id, day, type(e).__name__)

    def turns(self, conversation_id: str) -> list[tuple[str, str]]:
        """이 대화에서 오간 말 (말한 사람, 말) 순서대로."""
        with self.lock:
            day = self._index.get(conversation_id)
            if day is None:
                return []
            try:
                conversations = self._day(day)["conversations"]
            except _Unreadable:
                return []
            for c in conversations:
                if c["conversation_id"] == conversation_id:
                    return [(t["speaker"], t["text"]) for t in c["turns"]]
            return []

    def earlier_today(self, conversation_id: str, today: dt.date, limit: int = 6) -> list[tuple[str, str]]:
        """오늘 앞선 대화들의 마지막 몇 마디 (맥락용). 지금 대화는 빼고."""
        with self.lock:
            try:
                conversations = self._day(today)["conversations"]
            except _Unreadable:
                return []
            lines = [(t["speaker"], t["text"])
                     for c in conversations if c["conversation_id"] != conversation_id
                     for t in c["turns"]]
        return lines[-limit:] if limit else []

    def recent_senior(self, today: dt.date, days: int = 3, limit: int = 60) -> list[tuple[dt.date, str]]:
        """오늘까지 며칠 동안 어르신이 한 말 (날짜, 말). 오래된 것부터, 최근 limit개 (추천 #33의 입력).

        지난 날짜는 이미 읽어 둔 것이 아니면 파일에서 읽기만 하고 메모리에 남기지 않는다 (원문이 쌓이지 않게).
        """
        lines: list[tuple[dt.date, str]] = []
        with self.lock:
            for back in range(days - 1, -1, -1):
                day = today - dt.timedelta(days=back)
                try:
                    data = self._days.get(day) or (self._day(day) if day == today else self._load_readonly(day))
                    conversations = data["conversations"]
                except _Unreadable:
                    continue  # 그날만 건너뜀
                lines.extend((day, t["text"]) for c in conversations for t in c["turns"] if t.get("speaker") == SENIOR)
        return lines[-limit:] if limit else []

    def _load_readonly(self, day: dt.date) -> dict:
        """파일을 읽기만 한다. 깨진 파일을 옮기지 않는다 (_load는 기록할 때를 위해 옮김)."""
        path = self.path(day)
        if path is None or not path.exists():
            return {"conversations": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise _Unreadable from e
        if not isinstance(data, dict) or not isinstance(data.get("conversations"), list):
            raise _Unreadable
        return data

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
            raw = path.read_text(encoding="utf-8")
        except OSError as e:
            # 잠깐 잠긴 것일 수 있다 (백신 검사 등). 멀쩡한 파일을 옮기거나 덮어쓰지 않는다
            log.warning("대화 기록 파일을 지금 읽을 수 없음 (%s %s): %s", self.user_id, day, type(e).__name__)
            raise _Unreadable from e
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("conversations"), list):
            return data
        # 내용이 깨짐: 지우지 않고 옆에 두고 새로 시작한다. 앞서 옮겨 둔 것을 덮어쓰지 않게 시각을 붙인다
        broken = path.with_name(f"{path.stem}.broken-{dt.datetime.now():%Y%m%d%H%M%S%f}.json")
        try:
            path.replace(broken)
        except OSError as e:
            log.warning("깨진 대화 기록 파일을 옮기지 못함 (%s %s): %s", self.user_id, day, type(e).__name__)
            raise _Unreadable from e
        log.warning("대화 기록 파일이 깨져서 옮겨 두고 새로 시작 (%s %s)", self.user_id, day)
        return empty

    def _save(self, day: dt.date, data: dict):
        path = self.path(day)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)  # 쓰다가 꺼져도 파일이 깨지지 않게


class DbConversationLog:
    """ConversationLog와 같은 일을 DB(`companion.conversations`·`companion.turns`)에 한다 (#18, companion/db.py).

    - 대화는 시작한 날짜(started_at의 한국 날짜)에 들어간다. 파일과 같다
    - DB에 쓰거나 읽지 못하면 경고만 남기고 대화는 이어 간다 (읽기는 빈 결과). 로그에 원문을 남기지 않는다
    """

    def __init__(self, user_id: str, db):
        self.user_id = user_id
        self.db = db

    def record(self, *, conversation_id: str, started_at: dt.datetime, speaker: str, text: str,
               at: dt.datetime, handled_by: str | None = None):
        try:
            with self.db.connection() as conn:
                # 대화 줄과 말 줄을 한 문장으로: DB(서울)까지 왕복 한 번 (트랜잭션으로 나누면 BEGIN·두 INSERT·COMMIT
                # 네 번). 한 문장이라 둘 다 들어가거나 둘 다 안 들어감
                conn.execute(
                    """
                    WITH conv AS (
                        INSERT INTO companion.conversations (user_id, conversation_id, day, started_at)
                        VALUES (%(user)s, %(conv)s, %(day)s, %(started)s) ON CONFLICT DO NOTHING
                    )
                    INSERT INTO companion.turns (user_id, conversation_id, speaker, text, at, handled_by)
                    VALUES (%(user)s, %(conv)s, %(speaker)s, %(text)s, %(at)s, %(handled_by)s)
                    """,
                    {"user": self.user_id, "conv": conversation_id, "day": started_at.date(), "started": started_at,
                     "speaker": speaker, "text": clean_text(text), "at": at, "handled_by": handled_by},
                )
        except Exception as e:  # noqa: BLE001 - 기록을 못 해도 대화는 계속
            log.warning("대화 기록을 DB에 저장하지 못함 (%s): %s", self.user_id, type(e).__name__)

    def turns(self, conversation_id: str) -> list[tuple[str, str]]:
        rows = self._select(
            "SELECT speaker, text FROM companion.turns WHERE user_id = %s AND conversation_id = %s ORDER BY id",
            (self.user_id, conversation_id),
        )
        return [(r["speaker"], r["text"]) for r in rows]

    def earlier_today(self, conversation_id: str, today: dt.date, limit: int = 6) -> list[tuple[str, str]]:
        if not limit:
            return []
        rows = self._select(
            """
            SELECT t.speaker, t.text FROM companion.turns t
              JOIN companion.conversations c USING (user_id, conversation_id)
             WHERE c.user_id = %s AND c.day = %s AND c.conversation_id <> %s
             ORDER BY t.id DESC LIMIT %s
            """,
            (self.user_id, today, conversation_id, limit),
        )
        return [(r["speaker"], r["text"]) for r in reversed(rows)]

    def recent_senior(self, today: dt.date, days: int = 3, limit: int = 60) -> list[tuple[dt.date, str]]:
        if not limit:
            return []
        rows = self._select(
            """
            SELECT c.day, t.text FROM companion.turns t
              JOIN companion.conversations c USING (user_id, conversation_id)
             WHERE c.user_id = %s AND c.day BETWEEN %s AND %s AND t.speaker = %s
             ORDER BY c.day DESC, t.id DESC LIMIT %s
            """,
            (self.user_id, today - dt.timedelta(days=days - 1), today, SENIOR, limit),
        )
        return [(r["day"], r["text"]) for r in reversed(rows)]

    def day(self, day: dt.date) -> dict:
        """그날 대화를 하루 요약 배치(#29)가 읽는 형식으로 (samples/day_u_123.json, reports/models.py DayLog)."""
        rows = self._select(
            """
            SELECT c.conversation_id, c.started_at, t.speaker, t.text, t.at, t.handled_by
              FROM companion.conversations c
              JOIN companion.turns t USING (user_id, conversation_id)
             WHERE c.user_id = %s AND c.day = %s
             ORDER BY c.started_at, c.conversation_id, t.id
            """,
            (self.user_id, day),
        )
        conversations: dict[str, dict] = {}
        for r in rows:
            conv = conversations.setdefault(r["conversation_id"], {
                "conversation_id": r["conversation_id"],
                "started_at": _kst(r["started_at"]).isoformat(timespec="seconds"),
                "turns": [],
            })
            turn = {"speaker": r["speaker"], "text": r["text"], "at": _kst(r["at"]).isoformat(timespec="seconds")}
            if r["handled_by"]:
                turn["handled_by"] = r["handled_by"]
            conv["turns"].append(turn)
        return {"user_id": self.user_id, "date": day.isoformat(), "conversations": list(conversations.values())}

    def _select(self, sql: str, args: tuple) -> list[dict]:
        try:
            with self.db.connection() as conn:
                return conn.execute(sql, args).fetchall()
        except Exception as e:  # noqa: BLE001 - 맥락 없이 답하는 편이 대화를 끊는 것보다 낫다
            log.warning("대화 기록을 DB에서 읽지 못함 (%s): %s", self.user_id, type(e).__name__)
            return []


def _kst(at: dt.datetime) -> dt.datetime:
    return at.astimezone(KST)
