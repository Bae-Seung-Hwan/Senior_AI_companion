"""시간대. 공통 규칙: 시각은 한국 시간대를 명시한다."""

import datetime as dt

KST = dt.timezone(dt.timedelta(hours=9))


def parse_aware(value, *, default_tz: dt.tzinfo | None = KST) -> dt.datetime | None:
    """ISO 8601 시각. 시간대가 없으면 default_tz로 본다 (None이면 시간대 없는 값은 None). 못 읽으면 None."""
    try:
        at = dt.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if at.tzinfo is None:
        return at.replace(tzinfo=default_tz) if default_tz is not None else None
    return at
