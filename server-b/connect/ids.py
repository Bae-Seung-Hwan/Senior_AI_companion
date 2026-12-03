"""API의 문자열 ID ↔ DB의 bigint (docs/db/schema.sql 규칙: users.id = 123 ↔ "u_123")."""

import re

_ID = re.compile(r"(?P<prefix>[a-z]+)_(?P<num>[1-9]\d{0,17})", re.ASCII)


def to_ref(prefix: str, num: int) -> str:
    return f"{prefix}_{num}"


def from_ref(prefix: str, ref: object) -> int | None:
    """접두어가 맞고 숫자면 그 숫자, 아니면 None (없는 대상으로 다룸)."""
    if not isinstance(ref, str):
        return None
    m = _ID.fullmatch(ref)
    if not m or m["prefix"] != prefix:
        return None
    return int(m["num"])
