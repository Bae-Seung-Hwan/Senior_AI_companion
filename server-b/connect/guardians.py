"""어르신 앱이 보는 보호자 목록 + 번호 (#103, GET /senior/guardians).

A가 응급·위기 경고 뒤 `action: "call_guardian"`을 주면 앱이 첫 번째 보호자 번호로 전화 앱을 엽니다.
번호는 명세 7(A가 보는 사용자 정보)에 넣지 않고 앱 API로만 줍니다. 보호자 앱이 어르신 번호를
`GET /guardian/alerts/{id}`의 `phone`으로 받는 것과 같은 생각입니다 (docs/screens/guardian.md "전화 버튼과 어르신 번호").

- 사람: 활성 연결(`guardian_links.status = 'active'`)만, 탈퇴한 보호자는 뺌 (명세 7 `guardians`와 같은 사람들)
- 순서: 연결한 순서 (`linked_at`, 같으면 연결 id). 대표 보호자 칸이 아직 없어서. 명세 7 `guardians`와 같은 순서라
  A·앱이 같은 "첫 번째 보호자"를 봄
- phone: 보호자의 `users.phone` 그대로 (E.164, `+8210…`). 없으면 null (앱은 버튼을 두고 누르면 안내)
- 보호자가 번호 공개를 끄는 설정은 두지 않음: 보호자로 연결하는 것이 "응급 때 어르신이 연락할 수 있음"에 동의하는 것 (#103)
"""

from .ids import to_ref
from .users import User


def for_senior(conn, senior: User) -> dict:
    rows = conn.execute(
        """
        SELECT l.guardian_id, l.relation, g.display_name, g.phone
          FROM guardian_links l
          JOIN users g ON g.id = l.guardian_id AND g.deleted_at IS NULL
         WHERE l.senior_id = %s AND l.status = 'active'
         ORDER BY l.linked_at, l.id
        """,
        (senior.id,),
    ).fetchall()
    return {"guardians": [
        {"guardian_id": to_ref("u", r["guardian_id"]), "relation": _text(r["relation"]),
         "display_name": _text(r["display_name"]), "phone": _text(r["phone"])}
        for r in rows
    ]}


def _text(value: str | None) -> str | None:
    """빈 글자는 null로 (앱이 빈 이름·번호로 버튼을 만들지 않게)."""
    return (value.strip() or None) if value else None
