"""연결된 사람 목록 + 번호. 어르신 앱의 보호자 목록(#103, GET /senior/guardians)과 보호자 앱의 어르신 목록
(#51 G1, GET /guardian/seniors, 아래 `for_guardian`).

A가 응급·위기 경고 뒤 `action: "call_guardian"`을 주면 앱이 첫 번째 보호자 번호로 전화 앱을 엽니다.
번호는 명세 7(A가 보는 사용자 정보)에 넣지 않고 앱 API로만 줍니다. 보호자 앱이 어르신 번호를
`GET /guardian/alerts/{id}`의 `phone`으로 받는 것과 같은 생각입니다 (docs/screens/guardian.md "전화 버튼과 어르신 번호").

- 사람: 활성 연결(`guardian_links.status = 'active'`)만, 탈퇴한 보호자는 뺌 (명세 7 `guardians`와 같은 사람들)
- 순서: 연결한 순서 (`linked_at`, 같으면 연결 id). 대표 보호자 칸이 아직 없어서. 명세 7 `guardians`와 같은 순서라
  A·앱이 같은 "첫 번째 보호자"를 봄
- display_name: 보호자 호칭. 없으면 실명 + " 님"
- phone: 보호자의 `users.phone` 그대로. 없으면 null (앱은 버튼을 두고 누르면 안내). 형식은 여기서 검사하지 않음:
  E.164(`+8210…`)로 맞춰 저장하는 일은 가입·프로필(#39)에서 함
- 같은 보호자가 두 번 나오지 않음: 같은 두 사람의 활성 연결은 DB가 하나만 둠 (`guardian_links_active_pair`)
- 이용 정지(`suspended_at`)된 보호자도 빼지 않음: 정지는 모임 신고 때문이고, 응급 때 가족에게 전화하는 것까지 막으면 안 됨
- 보호자가 번호 공개를 끄는 설정은 두지 않음: 보호자로 연결하는 것이 "응급 때 어르신이 연락할 수 있음"에 동의하는 것 (#103)
"""

from .ids import to_ref
from .users import User


def for_senior(conn, senior: User) -> dict:
    return {"guardians": [
        {**link, "guardian_id": to_ref("u", link["guardian_id"])}
        for link in senior_links(conn, senior.id)
    ]}


def senior_links(conn, senior_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT l.guardian_id, l.relation, g.name, g.display_name, g.phone
          FROM guardian_links l
          JOIN users g ON g.id = l.guardian_id AND g.deleted_at IS NULL
         WHERE l.senior_id = %s AND l.status = 'active'
         ORDER BY l.linked_at, l.id
        """,
        (senior_id,),
    ).fetchall()
    return [
        {"guardian_id": r["guardian_id"], "relation": optional_text(r["relation"]),
         "display_name": optional_text(r["display_name"]) or honorific(r["name"]), "phone": optional_text(r["phone"])}
        for r in rows
    ]


def honorific(name: str | None) -> str | None:
    """호칭이 없으면 실명 + " 님" (alerts._senior_name과 같은 규칙). A가 "○○ 님께 전화할게요"라고 말할 이름 (#104 A 리뷰)"""
    name = optional_text(name)
    return f"{name} 님" if name else None


def optional_text(value: str | None) -> str | None:
    """빈 글자는 null로 (앱이 빈 이름·번호로 버튼을 만들지 않게)."""
    return (value.strip() or None) if value else None


def for_guardian(conn, guardian: User) -> dict:
    """보호자 앱 G1: 연결된 어르신의 호칭·번호 (guardian.md "번호를 주는 API"). G2·G3·G4 전화 버튼도 이 번호를 씀.

    사람·순서·빈 글자는 for_senior와 같은 규칙 (활성 연결, 탈퇴한 어르신은 뺌, 연결한 순서).
    senior_name은 alerts._senior_name과 같게 호칭, 없으면 실명 + " 님".
    """
    rows = conn.execute(
        """
        SELECT l.senior_id, s.name, s.display_name, s.phone
          FROM guardian_links l
          JOIN users s ON s.id = l.senior_id AND s.deleted_at IS NULL
         WHERE l.guardian_id = %s AND l.status = 'active'
         ORDER BY l.linked_at, l.id
        """,
        (guardian.id,),
    ).fetchall()
    return {"seniors": [
        {"senior_id": to_ref("u", r["senior_id"]), "senior_name": optional_text(r["display_name"]) or honorific(r["name"]),
         "phone": optional_text(r["phone"])}
        for r in rows
    ]}
