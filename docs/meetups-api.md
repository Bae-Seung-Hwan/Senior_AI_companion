# 모임 API (B 서버, #54 · #57)

구현은 `server-b/connect/meetups.py`, 테스트는 `server-b/tests/test_meetups.py`에 있습니다. 기존 DB에는 배포 전에 `server-b/migrations/007_meetups_request_id.sql`을 적용합니다.

| 메서드 | 경로 | 누가 | 설명 |
| --- | --- | --- | --- |
| GET | `/meetups/recommendations?user_id=&limit=&hobby=` | A (서버 키) | 명세 5. 응답·조건·`empty_reason` 순서 모두 mock(`tools/mocks/meetup_mock.py`)과 같음 |
| GET | `/senior/meetups?user_id=&limit=` | 앱 | 내 동네·관심사 모임. 명세 5와 같은 응답 |
| GET | `/senior/meetups/joined?user_id=` | 앱 | 참여 중인 모임(내가 연 것 포함), 시작 빠른 순. `{user_id, meetups}`, 모임마다 명세 5 칸(`match_reason` 제외) + `is_host`, `host_active`. 취소된 모임과 시작한 지 3시간이 지난 모임은 빠짐 |
| GET | `/senior/meetups/{meetup_id}?user_id=` | 앱 | 모임 상세. 명세 5 칸(`match_reason` 제외) + `is_member`, `is_host`, `host_active`, `is_open`(모집 중이고 시작 전이며 주최자가 활동 중) |
| POST | `/senior/meetups` | 앱 | 만들기. `{user_id, hobby, title, place_name, starts_at, capacity, description?, request_id?}` → `201 {meetup_id, joined_count: 1}`. 동네는 만든 사람의 `users.region_code` |
| POST | `/senior/meetups/{meetup_id}/join` | 앱 | 참여 `{user_id}` → `{meetup_id, joined_count}`. 이미 참여 중이면 그대로 200 |
| POST | `/senior/meetups/{meetup_id}/leave` | 앱 | 나가기 `{user_id}` → `{meetup_id, joined_count}` |

위치 매칭: 같은 행정동 코드(`region_code`)만. 좌표·주소는 받지도 저장하지도 않음.

만들기 입력은 hobby 1~20자, title·place_name 1~40자, starts_at은 시간대가 있는 ISO 시각으로 1시간 뒤부터 14일 뒤까지, capacity는 주최자를 포함한 2~50 정수입니다. description은 앞뒤 공백을 제거한 뒤 최대 500자이며 비어 있으면 NULL로 저장합니다. 유효하지 않은 입력은 `400 INVALID_REQUEST`, 동네가 없으면 `400 NO_REGION`입니다.

재시도에서 중복 생성을 방지하려면 같은 주최자와 UUID `request_id`를 사용합니다. 같은 키로 재시도하면 최초 생성 응답을 돌려줍니다.

모든 모임 API는 어르신 계정 전용입니다. 정지된 계정이 만들거나 참여하면 `403 FORBIDDEN`입니다. 모임이 없으면 `404 MEETUP_NOT_FOUND`입니다. 이미 참여 중이면 동네, 주최자 상태 또는 차단 관계가 바뀌었어도 현재 인원수와 함께 `200`을 반환합니다. 새로 참여하거나 나간 뒤 다시 참여할 때 동네가 다르거나 주최자가 정지·탈퇴했거나 주최자·활성 참여자와 차단 관계가 있으면 `404 MEETUP_NOT_FOUND`입니다. 만석은 `409 MEETUP_FULL`, 모집 마감·시작 이후는 `409 MEETUP_CLOSED`입니다. 활성 참여자는 차단 관계가 생겨도 나갈 수 있습니다. 활성 참여 기록이 없으면 `404 MEETUP_NOT_FOUND`, 주최자가 나가기를 요청하면 `400 HOST_CANNOT_LEAVE`입니다.

상세는 참여 중이 아니면 새로 참여할 때와 같은 조건(동네, 주최자 상태, 차단)으로 `404 MEETUP_NOT_FOUND`입니다. 참여 중이면 차단 관계가 생겨도 목록과 상세에 보입니다(나갈 수 있게). 주최자가 정지·탈퇴하면 참여자에게 `host_active: false`로 알립니다. 취소된 모임은 참여자에게도 `404`입니다. 주최자, 참여자 명단, 모임 설명은 내보내지 않습니다. 화면은 [모임 화면](screens/senior-meetups.md)에 있습니다.

## 명세·mock과 다른 점 / 남은 것

- 만들기·참여·나가기·참여한 모임·상세는 명세에 없는 앱 API. 공공장소인지는 이름만 받고 검사하지 않음
- 주최자가 모임을 취소·수정하는 API, 신고·차단 API(#56)는 없음
- 명세 5 "회의에서 정할 것"(#68)의 임시값(1시간~14일, 기본 3개, 글자 같을 때만 매칭)을 그대로 씀
