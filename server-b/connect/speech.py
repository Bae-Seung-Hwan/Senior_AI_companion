"""어르신에게 보내는 알림 문구 (docs/screens/senior-todos.md "알림 문구", "시각 읽는 법").

시각은 A의 음성 문구(server/companion/todos/speech.py)와 같은 규칙으로 읽습니다. 숫자 시각("15:30")이나
24시 표기는 쓰지 않습니다. 의료 표현("복용" 등)과 재촉하는 말("아직 안 드셨어요")은 쓰지 않습니다.
"""

from datetime import time
from typing import NamedTuple

HINT_NAMES = {"morning": "아침", "noon": "점심", "evening": "저녁", "bedtime": "주무시기 전"}


def korean_time(t: time) -> str:
    """08:00 → 오전 8시, 15:30 → 오후 3시 반, 00:05 → 밤 12시 5분, 12:00 → 낮 12시, 05:30 → 새벽 5시 반."""
    h, m = t.hour, t.minute
    if h == 0:
        part, hour = "밤", 12
    elif h < 6:
        part, hour = "새벽", h
    elif h < 12:
        part, hour = "오전", h
    elif h == 12:
        part, hour = "낮", 12
    else:
        part, hour = "오후", h - 12
    minute = "" if m == 0 else " 반" if m == 30 else f" {m}분"
    return f"{part} {hour}시{minute}"


def _has_final_consonant(word: str) -> bool | None:
    """마지막 글자에 받침이 있는지. 한글이 아니면 None."""
    last = word.rstrip()[-1:] or " "
    code = ord(last) - 0xAC00
    if not 0 <= code < 11172:
        return None
    return code % 28 != 0


def subject_particle(word: str) -> str:
    """이/가. 한글로 끝나지 않으면 "이(가)"."""
    final = _has_final_consonant(word)
    return "이(가)" if final is None else "이" if final else "가"


class Message(NamedTuple):
    title: str
    body: str


def reminder_message(kind: str, title: str, clock: time, time_hint: str | None, reminder_kind: str) -> Message:
    """할 일 알림 푸시 제목·본문.

    kind: 할 일 종류 (medication / appointment / task)
    reminder_kind: due(정한 시각) / repeat(다시 알림). before(미리 알림)는 아직 만들지 않음 (#77 정할 것 5)
    """
    if kind == "medication":
        push_title = "약 드실 시간이에요"
    else:
        push_title = title
    if reminder_kind == "repeat":
        return Message(push_title, f"{title}, 다시 알려 드려요")

    # 때(time_hint)로 등록한 것은 때 이름 + (시각): 화면 T1·T6과 같게
    when = f"{HINT_NAMES[time_hint]} ({korean_time(clock)})" if time_hint else korean_time(clock)
    if kind == "medication":
        return Message(push_title, f"{when} {title}")
    if kind == "appointment":
        return Message(push_title, f"{when}에 {title}{subject_particle(title)} 있어요")
    return Message(push_title, f"{when} {title}, 잊지 마세요")
