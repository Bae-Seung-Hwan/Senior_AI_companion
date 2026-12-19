# B 서버 (사람 연결)

할 일·보호자·모임·구독을 맡는 서버입니다. **Python 3.13 + FastAPI + PostgreSQL** ([기술 스택](../docs/tech-stack.md) 2·4장).
A 서버(`server/`)와는 [연결 지점 명세](../docs/api-contracts.md)대로 HTTP로만 주고받습니다.

> 지금은 **뼈대 + 할 일 API(#44) + 할 일 알림(#47) + 긴급 알림(#49) + 사용량·사용자 조회(명세 6·7)** 까지입니다 (등록·목록·상세·손으로 추가·고치기·지우기·끝냄·되돌리기, 알림 예약·보내기·T6 버튼, 명세 4 긴급 알림·보호자 G4·G5, 명세 6 대화 사용량, 명세 7 사용자·공유 범위). 할 일 mock(`tools/mocks/todo_mock.py`)·긴급 알림 mock(`tools/mocks/alert_mock.py`)·사용자 mock(`tools/mocks/user_mock.py`)과 **같은 경로·같은 응답 모양**이라, 앱·A는 주소만 바꾸면 이 서버에 붙습니다.

## 지금 있는 API

| API | 누가 부름 | 내용 |
| --- | --- | --- |
| `POST /todos` | A (서버 키) | 명세 1 할 일 등록. 같은 `request_id`면 `200` + 처음 결과 (그 할 일을 지운 뒤에도, #92 제안 2. 단 `time_hint`의 `next_at`은 **지금 설정** 기준: 그 사이 아침 시각을 바꿨으면 바뀐 시각), 같은 할 일이면 `409 DUPLICATE_TODO` + `existing_todo_id` (반복은 시작일을 보지 않고 끝나지 않은 반복끼리 비교, #92 제안 1). `reminder`는 다음 알림(`next_at`)이 실제로 폰에 갈지 (아래 "할 일 알림". 지금은 늘 `false`) |
| `GET /senior/todos?user_id=&date=` | 앱 (T1) | 그날(없으면 오늘)의 회차 목록. 반복은 그날 회차로 펼치고 `time_hint`는 그 사람의 기본 시각(`user_preferences`)으로 바꿔 `at`에 |
| `GET /senior/todos/{todo_id}?user_id=` | 앱 (T2) | 할 일 상세 (아래 "상세 응답") |
| `POST /senior/todos` | 앱 (T3) | 손으로 추가. 본문·검사·응답은 명세 1 `POST /todos`와 같고 `original_text`·`source`만 없음 (보내도 저장하지 않음). `source_type = 'manual'` |
| `PATCH /senior/todos/{todo_id}` | 앱 (T3) | 고치기. 보낸 칸만 바꾸고 상세와 같은 모양을 돌려줌 (아래 "고치기 규칙") |
| `DELETE /senior/todos/{todo_id}?user_id=` | 앱 (T4) | 지우기. `deleted_at`만 채우고(지난 완료 기록은 남음) 안 보낸 알림 취소. 이미 지운 자기 할 일이면 다시 `200` |
| `POST /senior/todos/{todo_id}/completions` | 앱 (T1) | 오늘 회차 끝냄. 처음이면 `201`, 이미 끝낸 회차면 `200` + 처음 기록. 그 회차의 안 보낸 알림(`reminders`)은 취소 |
| `DELETE /senior/todos/{todo_id}/completions/{날짜}?user_id=` | 앱 (T2) | 끝냄 되돌리기 (오늘 회차만). 끝낼 때 취소한 알림은 아직 그 시각 전이면 다시 예약 |
| `POST /senior/reminders/{reminder_id}/snooze` | 앱 (T6) | "10분 뒤에 다시 알려 줘요". 그 회차의 안 보낸 다시 알림을 누른 때부터 10분 뒤로. 이미 보냈거나 대답했으면 `409 REPEAT_NOT_AVAILABLE`, 10분 뒤가 방해 금지 시간이면 `409 QUIET_HOURS` (원래 다시 알림은 그대로) |
| `POST /senior/reminders/{reminder_id}/ack` | 앱 (T6) | 일정의 "알겠어요". 그 회차의 다시 알림만 취소 (끝냄으로 적지 않음). 일정이 아닌 알림이면 `400` (약·할 일은 "먹었어요"·"했어요"로 끝냄) |
| `GET /senior/guardians?user_id=` | 앱 (대화 화면) | 보호자 목록 + 번호 (#103). A가 `action: "call_guardian"`을 주면 앱이 첫 번째 보호자 번호로 전화 앱을 엶 (아래 "보호자 번호") |
| `POST /senior/signup` | 앱 (가입) | 어르신 가입 (#39). `201` + 프로필. 토큰의 `sub`를 `auth_identities`로 이음. 이미 이은 `sub`면 `409 ALREADY_SIGNED_UP` (아래 "어르신 가입·프로필") |
| `GET /senior/profile?user_id=` | 앱 (프로필) | 내 이름·호칭·생년·동네 (#39) |
| `PUT /senior/profile` | 앱 (프로필) | 프로필 고치기. 네 칸을 통째로 바꿈 (#39) |
| `GET /regions?q=` | 앱 (가입·프로필) | 동네(행정동) 이름으로 찾기, 20개까지 (#39) |
| `POST /senior/guardian-invites` | 앱 (내 보호자) | 보호자 초대 코드 만들기 (#40). `201` + `{invite_id, code, relation, expires_at}` (아래 "보호자 초대·연결") |
| `DELETE /senior/guardians/{guardian_id}?user_id=` | 앱 (내 보호자) | 보호자 연결 끊기 (#40). `200` + 남은 보호자 목록 (`GET /senior/guardians`와 같은 모양) |
| `POST /guardian/invites/accept` | 앱 (초대 받기) | 초대 수락, 처음이면 보호자 가입까지 (#40). `201` + `{guardian_id, senior_id, senior_name, relation, linked_at}` |
| `POST /alerts` | A (서버 키) | 명세 4-1 긴급 알림. `202` + `{alert_id, severity, deliveries}` (아래 "긴급 알림") |
| `PATCH /alerts/{alert_id}` | A (서버 키) | 명세 4-2 어르신의 선택. `200` + 같은 모양. 이미 대답한 알림이면 `409 ALREADY_RESPONDED`, 없으면 `404 NOT_FOUND` |
| `POST /guardian-reports/daily` | A (서버 키) | 명세 3 하루 요약. `202` + `{report_id, shared_sections, deliveries}`. 보호자 앱에 이미 공개한 날짜면 `409 ALREADY_SENT` (아래 "하루 요약") |
| `GET /usage/{user_id}/today` | A (서버 키) | 명세 6-1 대화 시작 전 확인. A는 `allowed`만 봄 (아래 "대화 사용량") |
| `POST /usage/conversations` | A (서버 키) | 명세 6-2 대화 1회 기록. 처음이면 `201`, 같은 `request_id`면 `200` (횟수를 늘리지 않음). 한도를 넘어도 거절하지 않음 |
| `GET /users/{user_id}` | A (서버 키) | 명세 7 사용자·공유 범위 (아래 "사용자 조회") |
| `GET /guardian/alerts?user_id=` | 앱 (G1) | 연결된 어르신들의 알림, 최근 것부터 (진행 중 알림 배너) |
| `GET /guardian/seniors?user_id=` | 앱 (G1) | 연결된 어르신의 호칭·번호, 연결한 순서대로 (아래 "보호자 번호") |
| `GET /guardian/seniors/{senior_id}/alerts?user_id=` | 앱 (G4) | 한 어르신의 알림 기록 |
| `GET /guardian/alerts/{alert_id}?user_id=` | 앱 (G5) | 알림 상세 + 어르신 번호 `phone`. **아무것도 바꾸지 않음** |
| `POST /guardian/alerts/{alert_id}/opened` | 앱 (G5) | 보호자가 G5를 봄 → 그 보호자의 안 보낸 줄 취소(재알림 등), 처음 연 시각 `opened_at` |
| `GET /guardian/seniors/{senior_id}/reports?user_id=` | 앱 (G1·G2) | 그 보호자가 받은 하루 요약, 최근 날짜부터. 날짜·`brief`·`opened_at`만 |
| `GET /guardian/reports/{report_id}?user_id=` | 앱 (G3) | 요약 상세, 공유한 항목만. **아무것도 바꾸지 않음** |
| `POST /guardian/reports/{report_id}/opened` | 앱 (G3) | 보호자가 G3을 봄 → 그 보호자의 안 보낸 줄 취소, 처음 연 시각 `opened_at` |
| `GET /health` | 배포 확인 | 살아 있는지 |
| `GET /docs` | 사람 | FastAPI가 만드는 API 문서 |

- 날짜·시각은 **그 어르신의 시간대**(`users.timezone`)로 셈하고, 응답 시각에도 그 시간대 오프셋을 붙입니다 (`2026-12-03T15:30:00+09:00`)
- 오류는 명세 공통 형식 `{"error": {"code", "message"}}`. 형식 오류는 FastAPI 기본(422)이 아니라 명세대로 `400 INVALID_REQUEST`
- 할 일 API는 **어르신 계정(`role: "senior"`)만** 씁니다. 보호자 `user_id`(시드 `u_789`)면 `403 NOT_SENIOR` (등록·목록·끝냄·되돌리기·상세·손으로 추가·고치기·지우기 모두)
- ID는 DB 숫자에 접두어: 사용자 `u_123`, 할 일 `t_1` (`docs/db/schema.sql` 규칙)

### 상세 응답 (T2)

```json
{
  "todo_id": "t_7", "kind": "medication", "title": "혈압약",
  "date": "2026-11-30", "time": null, "time_hint": "morning", "repeat": {"freq": "daily", "weekdays": null},
  "source_type": "voice",
  "clock": "08:00",
  "next_at": "2026-12-04T08:00:00+09:00",
  "reminder": false,
  "today": {"occurrence_date": "2026-12-03", "at": "2026-12-03T08:00:00+09:00", "completed": true, "completed_at": "2026-12-03T08:05:00+09:00"},
  "week": [{"date": "2026-11-30", "occurs": true, "completed": true}, "… 월~일 7개"],
  "spoken": {"original_text": "혈압약은 매일 아침 먹어야 해요", "said_on": "2026-11-30"}
}
```

- `date`: 한 번짜리는 그날, 반복은 시작일
- `clock`: 그 할 일의 시각 (`time_hint`는 그 사람의 기본 시각으로 바꾼 값). `null`이면 시각 미정 → "시간을 정하지 않아서 알림이 없어요"
- `next_at`: 다음에 알릴 시각. 끝낸 회차와 지난 시각은 건너뜀 (오늘 약을 드셨으면 내일 아침). 지난 한 번짜리면 `null`
- `reminder`: `next_at`에 폰으로 실제 알림이 가는지. 폰에 보내는 발송기가 없으면 늘 `false` (등록 응답의 `reminder`와 같은 뜻). 앱은 `true`일 때만 "소리로 알려 드려요"라고 함. 고치기(PATCH) 응답도 같음
- `today`: 오늘 회차가 있을 때만 (되돌리기 버튼). 없으면 `null`
- `week`: 반복만. 이번 주 월~일마다 회차가 있는지(`occurs`)와 끝냈는지. ✔(끝냄)·점(지난 회차인데 안 끝냄)·빈칸(회차 없음, 오늘 뒤)은 앱이 그림
- `spoken`: 말로 등록한 것(`voice`)만. 근거 발화는 **어르신 본인 앱에만** 내보냄 (보호자 API·로그에는 없음)

### 고치기 규칙 (T3)

- 바꿀 수 있는 칸: `kind`, `title`, `date`, `time`, `time_hint`, `repeat` (이름은 명세 1과 같음). 하나도 없으면 `400`
- **`time`·`time_hint`는 한 묶음**: 둘 중 하나라도 보내면 둘 다 그 값 (`{"time_hint": "evening"}`이면 `time`은 `null`). 둘 다 `null`이면 시각 미정
- **반복의 시각만 바꾸면 시작일은 그대로**: 지난 시작일이어도 되고, 지난 완료 기록도 그대로 (같은 `todo_id`). `date`를 **바꾸면** 오늘 이후여야 함 (편집 폼이 안 바꾼 지난 시작일을 같이 보내도 됨)
- **반복의 주기·요일을 바꾸면 오늘부터**: `date`를 안 바꿨으면 시작일을 오늘로 옮김. 새 요일이 지난 날에도 적용돼 원래 할 날이 아니던 날이 "안 함"으로 보이지 않게 (#89 A 재리뷰). 지난 완료 기록은 지우지 않음
- "바뀜"은 요청에 칸이 있는지가 아니라 **저장된 값과 다른지**로 봅니다 (날짜·시각·반복 모두)
- 반복 종료일(`repeat_until`)은 **반복을 끌 때만** 지웁니다. 시각·요일·시작일을 고쳐도 그대로 (PATCH로는 다시 넣을 수 없어서). 시작일이 종료일보다 뒤가 되면 `INVALID_DATE` (회차가 하나도 없어 목록에서 사라지므로). 단 반복이 **이미 끝났으면**(종료일이 오늘 전) 일정을 바꿀 때 `409 REPEAT_ENDED` (날짜를 안 보냈는데 "지난 날짜"라고 하지 않게). 제목·종류는 고칠 수 있음
- 한 번짜리를 반복으로 바꾸면 `date`를 안 바꿔도 오늘 이후부터. 반복을 한 번짜리로 바꿀 때 시작일이 지났으면 `date`를 같이 보내야 함 (`INVALID_DATE`)
- 날짜·시각·반복이 바뀌면: 한 번짜리는 지난 시각이 아니어야 하고(`INVALID_DATE`), 안 보낸 알림(`reminders`)은 모두 취소하고 새 날짜·시각으로 다시 예약. 제목·종류만 바꾸면 알림은 그대로
- 바꾼 결과가 다른 할 일과 같으면 `409 DUPLICATE_TODO` + `existing_todo_id` (등록과 같은 기준)
- 말로 등록한 것을 고쳐도 근거 발화(`original_text`)는 그대로 (그때 하신 말)

## 할 일 알림 (#47)

서버 안 스레드(`connect/notifier.py`)가 30초마다 돕니다 (tech-stack 3장: 시연까지는 Worker 대신 스레드). 규칙은 `docs/screens/senior-todos.md` T6과 `docs/db/README.md` 14.

- **줄 만들기**: 시각이 있는 할 일은 회차마다 정한 시각(`due`) 줄 하나. 등록·손으로 추가·고치기·되돌리기 때 **오늘·내일 회차**까지 만들고, 스레드가 10분마다 채워서 날이 바뀌면 다음 날 줄이 생깁니다. 시각 미정·지난 시각·끝낸 회차는 만들지 않음
- **고치기**: 날짜·시각·반복이 바뀌면 안 보낸 줄을 모두 취소하고 새로 예약. 그 회차가 이미 울렸으면 그날은 다시 울리지 않음
- **등록 응답의 `reminder`**: Expo 발송기와 활성 기기 토큰이 있어야 `true`가 될 수 있습니다. 다음 알림이 오늘·내일 회차면 그 회차에 `due` 줄이 만들어져 있어야 하며, 모레 이후 회차는 스레드가 그날 앞두고 채웁니다. 시각 미정이면 `false`입니다. 할 일과 알림 줄은 한 트랜잭션으로 커밋합니다.
- **보내기**: 때가 된 줄을 `FOR UPDATE SKIP LOCKED`로 하나씩 잠가 보냄 (서버가 둘이어도 한 번만). 줄마다 아래 순서 (**최대 한 번**: 약 알림이 두 번 가면 두 번 드실 수 있어서)
  1. 보내기 **전에** 줄을 `sent`로, `notification_deliveries`(subject_type `reminder`)를 `queued`로 넣고 커밋
  2. 보냄 (잠금 없이)
  3. 발송 기록을 `sent`/`failed`로 고침. 보내기가 실패하면 줄도 `failed`, 성공한 정한 시각 알림이면 다시 알림 줄을 만듦
  - 3에서 DB 오류가 나도 줄은 이미 `sent`라 **다시 보내지 않음** (발송 기록은 `queued`로 남음 = 보냈는지 모름). 1과 2 사이에 서버가 꺼져도 마찬가지
- **오류는 그 할 일·그 줄에서 끝냄**: 채우기는 할 일마다 savepoint, 보내기는 줄마다 트랜잭션. 채우기가 실패해도 보내기는 하고, 다음 채우기는 10분 뒤. 준비(1)하다 오류가 난 줄은 보내지 않고 `failed`. 로그에는 id와 예외 종류만 (제목·본문·원문 없음)
- **다시 알림**: 정한 시각 알림을 보내면 10분 뒤 `repeat` 줄 하나 (회차마다 한 번). 끝내거나(어디서든) "알겠어요"면 취소
- **버리는 줄** (`canceled`): 지운 할 일, 끝낸 회차, **30분 넘게 늦은 줄**(서버가 꺼져 있었음. 몇 시간 늦은 약 알림은 두 번 드시게 할 수 있어서), **방해 금지 시간에 걸린 다시 알림** (#77 정할 것 4)
- 정한 시각 알림은 방해 금지 시간이어도 보냄 (어르신이 직접 정한 시각, 정할 것 4 B 추천)
- **"10분 뒤에 다시 알려 줘요"가 방해 금지 시간에 걸리면 `409 QUIET_HOURS`** (예: 21:52에 누르면 22:02). 받아 주고 보낼 때 버리면 "다시 알려 드릴게요"라고 해 놓고 안 울려서. 스레드도 다시 알림의 방해 금지를 **정한 시각**으로 봐서, 21:59:50으로 받아 준 것을 22:00:10에 처리해도 보냄. 그 시각에 같은 할 일의 다른 줄이 있으면 1분 밀음. 원래 다시 알림 줄은 그대로라 그 시각(방해 금지 전)에 울림. 앱 T6은 "지금은 방해 금지 시간이라 다시 알려 드릴 수 없어요"
- 아직 안 함: 일정 1시간 전 미리 알림(`before`, 정할 것 5), 실패한 줄 다시 보내기, 보호자가 기본 시각을 바꿨을 때 다시 예약(#43)

### 알림 내용

| 할 일 | 푸시 제목 | 본문 |
| --- | --- | --- |
| 약 (`time_hint: morning`) | 약 드실 시간이에요 | 아침 (오전 8시) 혈압약 |
| 일정 | 치과 예약 | 오후 3시 반에 치과 예약이 있어요 |
| 할 일 | 은행 가기 | 오후 2시 은행 가기, 잊지 마세요 |
| 다시 알림 | (처음과 같음) | 혈압약, 다시 알려 드려요 |

시각은 A와 같은 읽는 법(`connect/speech.py`, 화면 문서 "시각 읽는 법" 표로 테스트). 푸시 `data`에는 앱이 T6을 열 값을 넣습니다: `{"type": "todo_reminder", "reminder_id", "reminder_kind", "todo_id", "todo_kind", "occurrence_date"}`.

### 보내는 쪽 (`B_NOTIFIER`)
- `log` (`CONNECT_ENV=dev`의 기본): 실제로 보내지 않고 로그만 남김. 줄은 `sent`로 적히므로 **로컬 확인용** (배포 기본은 `off`). **로그에는 제목(약 이름)·본문을 남기지 않음** (사용자·알림 ID만)
- `off`: 스레드를 켜지 않음
- `expo`: 활성 기기에 Expo Push로 보냅니다. 토큰이 없으면 `failed`와 `NO_PUSH_TOKEN`을 기록합니다.

### 보호자 기기 등록과 발송 확인 (#50)

- `PUT /guardian/push-token`은 `user_id`, `platform` (`ios`/`android`), Expo `token`을 받고 `{"registered": true}`를 돌려줍니다. 같은 토큰을 다시 등록하면 마지막에 등록한 보호자 계정에 연결됩니다. 앱 로그인 연동 전에는 다른 앱 API와 마찬가지로 `CONNECT_ENV=dev`에서만 호출할 수 있습니다.
- 기존 B DB에는 `006_expo_push_receipts.sql`을 적용하고 서버를 `B_NOTIFIER=expo`로 실행합니다. Expo 프로젝트에서 Push Security를 켰다면 서버 환경 변수 `EXPO_ACCESS_TOKEN`을 설정합니다. 앱 설정은 [앱 README](../app/README.md)를 참고하세요.
- `notification_deliveries.status = 'sent'`는 Expo가 한 기기 이상에 대한 발송 요청을 접수했다는 뜻입니다. 실제 단말 수신이나 열람을 보장하지 않습니다. `expo_push_receipts`에는 기기별 Expo ticket과 APNs·FCM 처리 결과를 저장합니다. 첫 조회는 접수 15분 뒤에 합니다. 긴급 알림의 모든 ticket이 영수증에서 실패하면 해당 발송을 `failed`(`EXPO_RECEIPTS_FAILED`)로 바꿉니다. 처음 A 요청에 반환한 응답에는 이후의 영수증 결과가 소급 적용되지 않습니다. `DeviceNotRegistered` 토큰은 발송 대상에서 제외하고, 발송 뒤 새로 등록된 토큰은 유지합니다.
- 보호자 토큰 등록만 제공하므로 Expo 모드에서 어르신 할 일 푸시는 현재 비활성입니다. 어르신 토큰이 없으면 등록 응답은 `reminder: false`, 발송 기록은 `NO_PUSH_TOKEN`입니다.
- 긴급 알림 푸시의 Expo 유효 시간은 30분입니다. 기기가 그보다 오래 오프라인이면 푸시가 만료될 수 있습니다. 오래된 알림이 뒤늦게 울리는 것을 피하기 위한 설정이며, 보호자 앱의 알림 기록은 남습니다.
- 발송 API가 `429`나 `5xx`를 반환하면 한 번 재시도합니다. 타임아웃처럼 접수 여부를 확인할 수 없으면 같은 푸시를 다시 보내지 않습니다. 푸시 영수증 조회는 24시간 동안 재시도합니다.

### mock과 다른 점
- 저장이 DB라 **껐다 켜도 남습니다**. 할 일 ID는 `t_001`이 아니라 `t_1`처럼 DB 번호입니다
- 끝냄의 `request_id`는 형식만 봅니다. `todo_completions`에 `request_id` 칸이 없어서, 같은 회차를 두 번 보내면 DB UNIQUE로 처음 기록이 돌아옵니다 (결과는 mock과 같음, #85)
- mock 전용 헤더(`X-Mock-Fail`, `X-Mock-Delay`)와 확인용 `GET /todos`는 없습니다
- 상세·손으로 추가·고치기·지우기는 **이 서버에만** 있습니다 (mock에는 없음). 앱 화면(T2~T4)을 만들 때 앱은 이 서버에 붙입니다

## 보호자 번호 (#103)

`GET /senior/guardians?user_id=u_123` → `{"guardians": [{"guardian_id": "u_789", "relation": "딸", "display_name": "지은 님", "phone": "+821012345678"}]}`

- **명세 7에 넣지 않고 앱 API로만**: 보호자 앱이 어르신 번호를 `GET /guardian/alerts/{id}`의 `phone`으로 받는 것과 같은 생각 ([보호자 화면](../docs/screens/guardian.md) "전화 버튼과 어르신 번호")
- **사람·순서**: 명세 7 `guardians`와 같음. 활성 연결만, 탈퇴한 보호자는 뺌, **연결한 순서**(`linked_at`, 같으면 연결 id). 대표 보호자 칸이 아직 없어서 앱은 첫 번째에게 걺. 보호자가 없으면 `[]`
- `phone`은 보호자의 `users.phone` 그대로, 없으면 `null` (앱은 버튼을 두고 누르면 안내). **형식은 아직 보장하지 않음**: E.164로 맞춰 저장하는 일은 가입·프로필(#39). `relation`도 비었으면 `null`
- `display_name`은 보호자 호칭, 없으면 실명 + " 님" (어르신 호칭과 같은 규칙)
- 같은 보호자는 한 번만 (활성 연결은 두 사람 사이에 하나, `guardian_links_active_pair`). 이용 정지된 보호자도 나옴: 정지는 모임 신고 때문이라 응급 연락까지 막지 않음 (긴급 알림 보호자도 같음)
- 보호자가 번호 공개를 끄는 설정은 두지 않음: 보호자로 연결하는 것이 "응급 때 어르신이 연락할 수 있음"에 동의하는 것. 초대·연결 안내(#43)에 적기로 함

반대 방향(보호자 앱 G1, #51)은 `GET /guardian/seniors?user_id=u_789` → `{"seniors": [{"senior_id": "u_123", "senior_name": "김영자 님", "phone": null}]}`

- 같은 규칙: 활성 연결만, 탈퇴한 어르신은 뺌, 연결한 순서, 빈 글자는 `null`. `senior_name`은 호칭, 없으면 실명 + " 님" (G5 `senior_name`과 같음)
- 앱은 G1 호칭·전화 버튼과 G3 전화 버튼에 씀. G5는 요청 하나로 그리려고 알림 상세의 `phone`을 그대로 씀
- 어르신 계정이면 `403 NOT_GUARDIAN`
- 어르신 계정만 (보호자면 `403 NOT_SENIOR`), 로그인 전이라 다른 앱 API처럼 `CONNECT_ENV=dev`에서만 열림

## 긴급 알림 (#49, 명세 4)

규칙은 [명세 4](../docs/api-contracts.md)·[보호자 화면](../docs/screens/guardian.md) G5와 mock(`tools/mocks/alert_mock.py`)과 같습니다.

- **severity 규칙** (서버가 정함): 사기 + `dismissed` → `medium`, 응급 + `no_response` → `high`. 그 밖은 A가 보낸 값 그대로. 4-1에 처음부터 선택이 들어 있으면 이 규칙을 먼저 적용
- **보내는 법**: `high`는 긴급 푸시를 **방해 금지 시간에도 바로** 보내고 5분 뒤 재알림(`re_alert`) 줄을 예약. `medium`·후속(`follow_up`)은 일반 푸시이고 그 보호자의 방해 금지 시간이면 끝나는 시각까지 `queued`
- **4-2로 바뀔 때**: `medium`→`high`(응급 무응답)면 안 보낸 줄을 취소하고 긴급으로 다시 보냅니다. 그 보호자에게 앞서 발송한 기록이 있을 때만 제목에 “다시 알림”을 붙입니다. `high`→`medium`(사기 괜찮아요)이면 재알림을 취소합니다. `dismissed`면 후속 푸시를 보내고 G5에서 반응을 확인할 수 있습니다.
- **같은 `request_id`**: 4-1·4-2 모두 새로 만들거나 보내지 않고 **지금 상태**를 같은 모양으로 돌려줌 (그 사이 4-2로 severity가 바뀌었으면 바뀐 값). 다른 사용자·다른 알림에 쓴 `request_id`면 `400`
- **보낸다고 하지 않음** (#90과 같은 원칙): 폰에 실제로 보내는 발송기(Expo 푸시, #50)가 없으면 `alert` 줄이 모두 `failed` + `NO_PUSH_SENDER`. A는 응급인데 `alert` 줄이 전부 `failed`(또는 보호자가 없어 `deliveries: []`)면 어르신께 119를 직접 안내
- **처음 푸시는 요청 안에서** 보내고 커밋함 (트랜잭션 안에서 보내므로 커밋이 실패하면 두 번 갈 수 있음. 긴급 알림은 안 가는 것보다 두 번이 나아서 이 순서)
- **잠금 화면**에는 어르신 호칭, 알림 유형, 감지 시각을 표시합니다. 후속 푸시는 호칭과 함께 사기는 ‘이전 알림에 어르신 응답이 있어요’, 응급은 ‘이전 알림에 안심 소식이 있어요’를 표시합니다. 상세 사유, 근거 발화, 어르신의 실제 응답은 G5에서 확인합니다. 푸시 `data`는 `{"type": "guardian_alert", "alert_id", "senior_id", "kind"}`입니다.
- **기다리던 줄** (할 일 알림과 같은 스레드): 재알림은 한 번. 보낼 때 **연결이 끊긴 보호자**(`UNLINKED`), **이미 `medium`으로 내려간 알림의 재알림**(`SEVERITY_LOWERED`), **30분 넘게 늦은 줄**(`STALE`, 서버가 꺼져 있었음)은 `canceled`
- **G5 상세**: 근거 발화(`evidence`)는 어르신이 **긴급 알림 동의**(`consent_events`의 `emergency_alert`)를 했을 때만. 그 보호자의 발송 줄(`deliveries`)도 줌
- **열어 본 기록**: 보호자 화면 문서의 "열어 본 기록" 규칙 그대로 (한 트랜잭션에서 그 보호자의 줄을 잠그고 → 안 보낸 줄 취소 → `opened_at`이 빈 보낸 줄에 지금 시각). 다시 열어도 처음 시각은 그대로. **G5 GET과 나눔**: 화면 데이터를 다시 불러오는 것(새로고침·재시도)이 열어 본 것으로 세지지 않게, 앱이 화면을 보여 준 뒤 한 번 부름 (mock과 같음)
- 보호자 앱 API도 로그인 전이라 `CONNECT_ENV=dev`에서만 열림 (아래). 연결(`guardian_links` `active`)된 어르신의 알림만 보이고, 아니면 `404 NOT_FOUND`. 보호자가 아니면 `403 NOT_GUARDIAN`
## 보호자 하루 요약 G2·G3 (#51)

- **공개한 요약만**: 그 보호자에게 발송을 시도한 요약 또는 이미 열어 본 요약. 푸시 토큰이 없거나 푸시가 실패해도 앱에서 볼 수 있습니다. 예약 중인 요약은 숨깁니다.
- **공유 범위**: 보호자별 앱 공개 시점 범위와 현재 `share_*` 동의의 교집합. 기존 발송 기록에 범위가 없으면 기본 요약만 표시합니다. `completed_todos`는 일정 동의, `mood_level`은 기분 동의가 양쪽에 있어야 보입니다.
- **열어 본 기록**: G5와 같은 순서 (잠금 → 안 보낸 줄 취소 → 빈 `opened_at`에 지금 시각). 상세 GET과 나눔
- 연결이 끊긴 어르신의 요약은 목록이 비고 상세는 `404 NOT_FOUND`

- 아직 안 함(긴급 알림): 같은 종류 알림 10분 안 묶기(#68), `category`·`stage` 저장(guardian.md "정할 것" 6), 실패한 줄 다시 보내기

## 하루 요약 (명세 3, #48)

- 사용자·날짜당 요약 하나 (`daily_reports`). 보호자 앱에 공개하기 전에는 같은 날짜로 다시 오면 덮어씀. 공개한 뒤 새 요청이면 `409 ALREADY_SENT`
- 받은 `request_id`는 덮어쓴 뒤에도 다 기억함 (`daily_report_requests`). 예전 `request_id`로 다시 와도 새로 처리하지 않고 지금 요약으로 `202`. 다른 사용자에게 쓴 `request_id`면 `400`
- `generated_at`이 저장된 요약보다 이르면(늦게 도착한 옛 판) 덮어쓰지 않고 지금 요약으로 `202`. 같으면 덮어씀
- 덮어쓰기와 `request_id` 기록은 한 savepoint 안에서 함. 같은 `request_id` 재전송이 요약 줄 잠금을 기다리는 사이 더 새 요약이 들어와도 옛 내용을 되살리지 않음
- `shared_sections`: 어르신이 **지금** 공유에 동의한(`share_*` 최신 값) section. 내용이 비어도 넣음 (`mood_level`·`completed_todos`가 따로 가서). 정한 적 없으면 공유하지 않음. 응답할 때마다 지금 동의로 셈
- `deliveries`: 연결된 보호자마다 `report` 한 줄을 `scheduled`로. 덮어쓸 때는 그 사이 새로 연결된 보호자 줄만 더함. 연결이 끊긴 보호자의 줄은 남지만 응답에는 안 나옴. 보호자가 미리 열어 봐서 `canceled`된 줄은 덮어써도 다시 걸지 않음. 보호자가 없으면 `[]`
- **요약 발송 예약 (#52)**: 수신 시 현재 등급으로 예약합니다. 기본·프리미엄은 요약 날짜의 어르신 기본 시각, 무료는 어르신 시간대 일요일 21시부터 묶음으로 보냅니다. 보호자 시각은 보호자 현지 시각으로 해석합니다. 보호자 현지 날짜에서 지정 시각이 요약의 기본 발송 시각보다 이르면 보호자 현지 기준 다음 날 그 시각으로 예약합니다. 이미 발송을 시도한 무료 묶음에 늦게 들어온 요약은 다음 주로 예약합니다.
- **보호자 설정**: `GET /guardian/preferences?user_id=…`, `PUT /guardian/preferences` (본문 `user_id`, `report_receive_time: "HH:MM" | null`). `null`은 기본 시각입니다. 시각을 바꾸면 이미 예약된 요약에도 적용합니다.
- **알림 스레드**: 방해 금지 시간이 끝날 때까지 기다리고, 해제된 보호자 연결은 취소합니다. 무료 주간 푸시는 보호자·어르신당 한 번이며 각 요약의 발송 기록을 남깁니다. 로그 발송기에서는 예약을 보존합니다. 실기기 푸시에는 실제 발송기(#50)가 필요합니다.
- **앱 공개와 푸시 결과**: 발송 작업을 선점하면서 보호자별 공유 범위를 저장하고 앱에 공개합니다. 이후 동일 날짜의 새 내용은 `409 ALREADY_SENT`, 동일 `request_id` 재전송은 기존 결과를 반환합니다. 푸시 호출 결과가 불명확하면 `SEND_UNCONFIRMED`를 남기고 앱 공개를 유지합니다. 푸시는 자동으로 다시 보내지 않습니다.
- 보호자 계정이면 `403 NOT_SENIOR`

## 대화 사용량 (명세 6)

- 한도는 등급(명세 7 `plan`)으로 정함: `free` 하루 **10회**(임시, 명세 6 "회의에서 정할 것"), `basic`·`premium` 무제한(`limit: null`). 체험(`trial`)·유예(`grace`)는 그 등급 그대로. 체험은 `trial_ends_at`, `active`는 `current_period_end`가 지나면 `free` (status를 바꾸는 웹훅 #60 전에도). 유예는 스토어가 결제를 다시 해 보는 동안이라 기간이 지나도 유료
- 날짜는 **사용자 시간대 자정** 경계 (`users.timezone`). 6-2는 A가 보낸 `started_at`의 날짜로 셈: B 장애 뒤 늦게 기록해도 대화한 날짜에 들어감. 48시간 넘게 전이거나 10분 넘게 뒤면 `400`
- 대화 하나에 `usage_conversations` 한 줄 (`request_id` PK), 횟수는 줄을 세서 냄 (따로 저장하지 않음)
- **한도를 넘어도 기록은 받음**: `201` + `allowed: false` (`used`가 `limit`보다 클 수 있음, `remaining`은 0 아래로 내려가지 않음)
- **같은 `request_id`**: 횟수를 늘리지 않고 `200` + 그 날짜의 **지금** 횟수 (긴급 알림과 같은 원칙). 다른 사용자로 보내면 `400`
- 보호자 계정도 막지 않음 (명세 6에 없는 에러라서). A는 어르신만 부름

## 사용자 조회 (명세 7)

- **꼭 필요한 것만**: 실명·전화번호·생년·행정동·주소는 넣지 않음
- `area_name`: `users.region_code` → `regions.name`("서울 강남구 역삼1동")에서 **마지막 행정동을 뗀 시·구까지** ("서울 강남구", "경기 성남시 분당구"). 두 마디짜리도 마지막은 행정동이라 뗌 ("세종 한솔동" → "세종"). 지역이 없으면 `null`
- `plan`: 살아 있는 구독(`trial`·`active`·`grace`)의 등급, 없거나 끝났으면 `free`
- `guardians`: `active` 연결만, 탈퇴한 보호자는 뺌. `sharing`: `consent_events`의 `share_*` 최신 값, 정한 적 없으면 `granted: false`·`decided_at: null`
- `preferences`: `user_preferences` (행이 없으면 schema.sql 기본값). 방해 금지를 끈 사용자(둘 다 null)는 `quiet_hours: null`. 보호자는 `{quiet_hours}`만
- `updated_at`: 설정·공유 범위·연결(해제 포함)·보호자 탈퇴·구독·프로필 중 마지막으로 바뀐 시각. 호칭·지역(`area_name`)은 `PUT /senior/profile`이 남기는 `users.profile_updated_at`으로 봄 (#39). 시간대는 바꾸는 API가 없어서 가입 시각까지만 봄
- 탈퇴한 사용자는 `404 USER_NOT_FOUND`

## 어르신 가입·프로필 (#39)

- 칸: `name`(실명, 필수, 20자까지), `display_name`(AI와 보호자 화면이 부르는 호칭, 예: "김영자 님", 비우면 `null`), `birth_year`(1900~올해), `region_code`(`GET /regions`에서 고른 행정동 코드). 응답에는 `user_id`와 `region_name`("서울 강남구 역삼1동")을 더 줌
- `display_name`은 20자까지 받으며, 앱이 생성한 기본 호칭(`name` + " 님")은 22자까지 받을 수 있음
- 가입: 토큰이 있으면 그 `sub`를 `auth_identities`(`provider='supabase'`)에 넣어 이음. 같은 `sub`로 다시 가입하면 `409 ALREADY_SIGNED_UP` (동시에 눌러도 계정은 하나). `CONNECT_ENV=dev`에서 토큰 없이 부르면 `users`만 만들고 돌려준 `user_id`로 씀
- 고치기: `PUT`이라 안 보낸 칸은 `null`로 바뀜 (`name`은 늘 필요). 바꾼 시각은 `users.profile_updated_at` (명세 7 `updated_at`)
- 동네 찾기: `regions.name`에 `q`가 들어간 것. **`regions` 표는 아직 비어 있어서** 행정동 목록을 넣기 전에는 결과가 없음
- 보호자 계정은 `403 NOT_SENIOR` (보호자 가입은 아래 "보호자 초대·연결")

## 보호자 초대·연결 (#40)

표는 `schema.sql`에 있던 `guardian_invites`·`guardian_links`를 그대로 써서 **마이그레이션이 없습니다** (`connect/invites.py`).

1. 어르신이 `POST /senior/guardian-invites` `{user_id, relation}` → `{"code": "K7Q2M9XA", "expires_at": "2026-12-06T10:00:00+09:00", …}`. `relation`(예: "딸", 20자까지)은 연결에 그대로 들어감. 앱은 코드와 수락 화면 링크를 휴대폰 공유 창(카카오톡 등)으로 보냄
2. 자녀가 `POST /guardian/invites/accept` `{code, name, display_name, phone}`. 처음이면 같은 트랜잭션에서 `role = 'guardian'` 계정을 만들고 토큰의 `sub`를 `auth_identities`에 이음. 이미 보호자 계정이면(토큰의 사용자, dev에서는 `user_id`) 이름 칸은 무시
3. 어르신이 `DELETE /senior/guardians/{guardian_id}` → 연결을 `revoked`(`revoked_at`, `revoked_by` = 어르신)로. 행은 지우지 않음

- **코드**: 8자, 헷갈리는 글자(0·O·1·I·L) 없는 대문자·숫자. 띄어쓰기·하이픈·소문자로 적어도 받음. **72시간 뒤 만료, 한 번만** (`used_at`). 확인은 서버에서만
- **연결 대상은 코드가 정함**: 본문에 어르신 id를 받지 않아서 초대한 어르신이 아닌 사람에게 붙을 수 없음
- **실패하면 아무것도 남기지 않음**: 없는 코드 `404 INVITE_NOT_FOUND`(탈퇴한 어르신의 코드 포함), 쓴 코드 `409 INVITE_USED`, 지난 코드 `410 INVITE_EXPIRED`, 이미 연결된 보호자 `409 ALREADY_LINKED`(코드는 안 쓴 채로 남음), 어르신 계정 `403 NOT_GUARDIAN`, 이름 없음·틀린 번호 `400`. 이때 보호자 계정도 만들지 않음. 같은 코드를 동시에 내도 행을 잠가서 한 사람만 연결됨
- **번호**: `phone`은 `010-1234-5678`처럼 적어도 E.164(`+821012345678`)로 바꿔 `users.phone`에 저장. 비우면 `null`. 연결된 어르신이 응급 때 이 번호로 전화함 (위 "보호자 번호")
- **끊으면 바로 막힘**: 보호자 API(`/guardian/...`)와 요약·알림 발송이 모두 `status = 'active'` 연결만 보기 때문에, 끊은 다음 요청부터 그 어르신의 요약·알림이 안 보이고(`404`·빈 목록) 기다리던 발송은 보낼 때 `canceled`(`UNLINKED`)가 됨. 다시 초대해서 수락하면 새 연결 행이 생김
- 보호자 수 제한은 없음. 쓰지 않은 초대 코드를 따로 취소하는 API도 없음 (기한이 지나면 못 씀)
- 알림톡 초대(`invitee_phone`)는 아직 없음. 카톡 공유(링크)만

## 설정 (환경 변수)

| 변수 | 뜻 |
| --- | --- |
| `DATABASE_URL` | PostgreSQL 주소. 필수 |
| `CONNECT_ENV` | `dev`면 로컬 개발. 기본(`prod`)은 아래 두 줄을 지킴 |
| `AUTH_JWKS_URL` | 앱 로그인 토큰(JWT, ES256) 공개 키 주소 (#4, `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`). 없으면 배포에서 앱 API가 401 |
| `AUTH_JWT_AUDIENCE` | 토큰의 `aud`. 기본 `authenticated` |
| `B_SERVER_KEY` | A → B 서버끼리 키 (`Authorization: Bearer …`). `prod`에서는 없으면 켜지지 않음 |
| `CORS_ORIGINS` | 웹으로 띄운 앱 주소 (쉼표로 여럿). 기본 `http://localhost:8081` |
| `B_NOTIFIER` | `expo`(Expo Push 및 영수증 조회) / `log`(로그만, `dev` 기본) / `off`(배포 기본) |
| `EXPO_ACCESS_TOKEN` | Expo 프로젝트에서 Push Security를 켰을 때 사용하는 선택 설정 |

**앱 API 사용자 (#4)**: `Authorization: Bearer <JWT>`가 있으면 토큰의 `sub`를 `auth_identities`(`provider='supabase'`)로 찾아 그 사용자로 봅니다 (본문·쿼리의 `user_id`는 무시). `CONNECT_ENV=dev`에서는 토큰이 없거나 `AUTH_JWKS_URL`이 설정되지 않았을 때 `user_id`를 사용합니다. 배포에서는 유효한 토큰이 필요합니다 (`connect/auth.py`, `connect/main.py` `app_user_ref`). `auth_identities` 행은 가입(`POST /senior/signup`, #39)과 보호자 초대 수락(`POST /guardian/invites/accept`, #40)이 만듭니다. 옛 DB에는 `migrations/005_auth_identities_supabase.sql`을 넣습니다.

## 로컬에서 띄우기

PostgreSQL 15 이상이 필요합니다 (`NULLS NOT DISTINCT`). Supabase 프로젝트가 생기기 전에는 로컬 PostgreSQL을 씁니다.

```bash
cd server-b
pip install -r requirements-dev.txt

# DB 만들기 (스키마 + 시연 사용자 u_123 어르신, u_789 보호자)
createdb connect_dev
psql -d connect_dev -v ON_ERROR_STOP=1 -f ../docs/db/schema.sql -f db/seed_demo.sql

CONNECT_ENV=dev DATABASE_URL=postgresql://localhost/connect_dev uvicorn connect.main:app --port 8100
```

**전에 만든 DB**는 `migrations/`의 SQL 가운데 그 DB를 만든 뒤에 생긴 것을 번호 차례로 넣습니다. 새로 만드는 DB는 `schema.sql`에 이미 들어 있어서 넣지 않습니다. 파일마다 여러 번 넣어도 결과가 같게 씁니다.

```bash
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/001_todos_repeat_dup.sql   # #107 전에 만든 DB
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/002_alerts_helpline.sql    # #109 전에 만든 DB
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/003_report_delivery.sql    # #52 전에 만든 DB
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/004_interest_response_snapshot.sql  # 관심사 응답 스냅샷 이전 DB
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/005_auth_identities_supabase.sql   # JWT 인증 이전 DB
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/006_expo_push_receipts.sql  # #50 전에 만든 DB
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/007_meetups_request_id.sql  # #54 전에 만든 DB
psql -d connect_dev -v ON_ERROR_STOP=1 -f migrations/008_users_profile_updated_at.sql  # #39 전에 만든 DB
```

| 파일 | 바꾸는 것 |
| --- | --- |
| `001_todos_repeat_dup.sql` | `todos_no_dup`을 한 번짜리만, `todos_user_date` 추가 (#92 반복 중복 기준). 안 넣으면 반복 뒤 같은 한 번짜리를 등록할 때 500 |
| `002_alerts_helpline.sql` | `alerts.user_response` CHECK에 `helpline_requested` 추가 (#109). 안 넣으면 A가 109 선택을 보낼 때 500 |
| `003_report_delivery.sql` | 보호자 요약 수신 시각, 주간 묶음, 발송 당시 공유 범위, 준비 실패 횟수 저장 (#52). 발송 준비가 3번 실패하면 해당 줄을 `REPORT_PREPARATION_FAILED`로 종료한다. PR 검증 중 이전 버전의 `003`을 적용한 DB에도 다시 실행할 수 있다. 기존 대기 줄은 발송기가 처음 처리할 때 예약하며, 발송 시각이 이미 지난 유료 일간 요약은 공유 범위를 저장해 앱에만 공개 |
| `004_interest_response_snapshot.sql` | 관심사 요청 재시도 시 최초 응답을 재현할 수 있도록 목록 스냅샷을 저장 (#53) |
| `005_auth_identities_supabase.sql` | 앱 JWT의 Supabase 계정을 연결할 수 있도록 `auth_identities.provider`에 `supabase`를 추가 (#4) |
| `006_expo_push_receipts.sql` | Expo ticket과 기기별 발송 영수증 저장 (#50) |
| `007_meetups_request_id.sql` | 모임 만들기 재시도 중복 방지용 `meetups.request_id`와 `(host_id, request_id)` 유니크 인덱스 (#54) |
| `008_users_profile_updated_at.sql` | 어르신 프로필을 바꾼 시각 `users.profile_updated_at` 추가 (#39). 안 넣으면 `PUT /senior/profile`과 명세 7이 500 |

보호자 초대·연결(#40)은 원래 스키마의 `guardian_invites`·`guardian_links`를 써서 더 넣을 것이 없습니다.

- 앱: `app/.env.local`에 `EXPO_PUBLIC_TODO_URL=http://127.0.0.1:8100` (나머지는 mock 그대로). 웹 앱을 8081이 아닌 포트로 띄우면 `CORS_ORIGINS`에 그 주소를 넣습니다
- A: `python -m companion.api_server --todos-url http://127.0.0.1:8100 --alerts-url http://127.0.0.1:8100 --users-url http://127.0.0.1:8100` (할 일·긴급 알림·사용량·사용자). A는 환경 변수 `B_SERVER_KEY`가 있으면 `Authorization: Bearer`로 보내므로, B를 키와 함께 띄웠으면 A에도 같은 값을 줍니다 (`CONNECT_ENV=dev`에서 키 없이 띄우면 둘 다 필요 없음)

## 테스트

```bash
cd server-b
TEST_DATABASE_URL=postgresql://localhost/connect_test python -m pytest -q
uvx ruff@0.17.6 check .   # CI와 같은 버전
```

- 테스트는 **실제 PostgreSQL**에서 돕니다. 테스트마다 `public` 스키마를 지우고 `docs/db/schema.sql`과 `db/seed_demo.sql`을 새로 넣으니, **테스트 전용 DB**를 쓰세요
- `TEST_DATABASE_URL`이 없으면 DB 테스트는 건너뜁니다 (CI에서는 실패로 봄). CI는 `postgres:17` 서비스로 돌립니다
- 시각은 `get_now`를 바꿔 끼워서 고정합니다 (2026-12-03 목요일 오전 10시, `tests/conftest.py`)

## 폴더

```
server-b/
  connect/
    main.py      FastAPI 앱, 경로, 의존성 (DB 연결, 지금 시각, 서버 키, 앱 사용자)
    todos.py     할 일 규칙: 명세 1 검사·등록, 회차 펼치기, 상세·고치기·지우기, 끝냄·되돌리기
    occurrences.py  회차 계산 (어느 날 몇 시에 있는지)
    reminders.py 알림 줄 예약·취소, T6 버튼 (미루기·알겠어요)
    alerts.py    긴급 알림: 명세 4-1·4-2, 보호자 G4·G5·열어 본 기록, 미룬 줄·재알림 보내기
    guardian_reports.py  보호자 하루 요약 G2 목록·G3 상세·열어 본 기록
    report_delivery.py   요약 예약·발송과 보호자 수신 시각
    guardians.py 연결된 사람 + 번호: 어르신 앱 보호자 목록(#103), 보호자 앱 어르신 목록(G1)
    push.py      보내는 쪽(Sender)과 푸시 모양, 로그만 남기는 LogSender
    notifier.py  알림 보내는 스레드 (할 일 알림 → 긴급 알림 차례로)
    reports.py   하루 요약 받기 (명세 3): 저장·덮어쓰기, 공유 범위, 발송 줄
    usage.py     대화 사용량 (명세 6): 하루 횟수, 기록
    profile.py   사용자·공유 범위 조회 (명세 7), 지금 등급
    speech.py    알림 문구, 시각 읽는 법
    users.py     사용자·시간대·time_hint 기본 시각 읽기
    config.py    환경 변수
    errors.py    명세 공통 에러 형식
    ids.py       "u_123" ↔ 123
  db/seed_demo.sql   로컬·시연 사용자
  migrations/        전에 만든 DB에 넣는 스키마 변경 (번호 차례)
  tests/
```

## 다음에 할 것

- [x] 로그인(#4): 앱 토큰(JWT) 확인 → 앱 API를 배포에서도 열기 (가입 #39 전이라 auth_identities는 손으로 넣음)
- [x] 할 일 상세·손으로 추가·고치기·지우기 (`docs/screens/senior-todos.md` "B 서버에 필요한 것")
- [ ] 앱 T2~T4 화면 (#46)
- [x] 알림 예약·보내기 (#47): `reminders` 줄, 서버 안 스레드, T6 버튼
- [ ] #50 개발 빌드에서 Expo 푸시 수신과 상세 열기 확인
- [x] 명세 4 긴급 알림, 보호자 G4·G5 API (#49)
- [x] 명세 6·7 대화 사용량·사용자 조회
- [x] 명세 3 하루 요약 받기 (#48)
- [x] 하루 요약 발송 스케줄 (#52), 보호자 G2·G3 요약 API
- [ ] Supabase 프로젝트에 붙이기, 동아 클라우드 VM 배포 (systemd, tech-stack 3장·7장 4번)
- [x] 스키마를 바꿀 때는 `server-b/migrations/`에 SQL 파일을 차례로 쌓기 (tech-stack 4장, 첫 파일 001)
