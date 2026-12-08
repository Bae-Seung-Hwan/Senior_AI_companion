"""회차 계산: 할 일이 어느 날 몇 시에 있는지. 할 일 API(todos)와 알림(reminders)이 같이 씀."""

from datetime import date, time

from .users import User

WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def clock_of(todo: dict, user: User) -> time | None:
    """그 할 일의 시각. time_hint는 그 사용자의 기본 시각. 시각 미정이면 None."""
    if todo["time"] is not None:
        return todo["time"]
    if todo["time_hint"] is not None:
        return user.hint_times[todo["time_hint"]]
    return None


def occurs_on(todo: dict, the_date: date) -> bool:
    """그날 회차가 있는지. 한 번짜리는 그날만, 반복은 시작일부터 (매주는 그 요일만)."""
    if todo["repeat_freq"] is None:
        return the_date == todo["date"]
    if the_date < todo["date"] or (todo["repeat_until"] is not None and the_date > todo["repeat_until"]):
        return False
    return todo["repeat_freq"] == "daily" or WEEKDAYS[the_date.weekday()] in (todo["repeat_weekdays"] or [])
