# B 서버 (사람 연결)

할 일·보호자·모임·구독을 맡는 서버입니다. **Python 3.13 + FastAPI + PostgreSQL** ([기술 스택](../docs/tech-stack.md) 2·4장).
A 서버(`server/`)와는 [연결 지점 명세](../docs/api-contracts.md)대로 HTTP로만 주고받습니다.

> 지금은 **뼈대 + 할 일 API(#44)** 까지입니다. 할 일 mock(`tools/mocks/todo_mock.py`)과 **같은 경로·같은 응답 모양**이라, 앱·A는 주소만 바꾸면 이 서버에 붙습니다.

## 지금 있는 API

| API | 누가 부름 | 내용 |
| --- | --- | --- |
| `POST /todos` | A (서버 키) | 명세 1 할 일 등록. 같은 `request_id`면 `200` + 처음 결과 (그 할 일을 지운 뒤에도, #92 제안 2. 단 `time_hint`의 `next_at`은 **지금 설정** 기준: 그 사이 아침 시각을 바꿨으면 바뀐 시각), 같은 할 일이면 `409 DUPLICATE_TODO` + `existing_todo_id` |
| `GET /senior/todos?user_id=&date=` | 앱 (T1) | 그날(없으면 오늘)의 회차 목록. 반복은 그날 회차로 펼치고 `time_hint`는 그 사람의 기본 시각(`user_preferences`)으로 바꿔 `at`에 |
| `POST /senior/todos/{todo_id}/completions` | 앱 (T1) | 오늘 회차 끝냄. 처음이면 `201`, 이미 끝낸 회차면 `200` + 처음 기록. 그 회차의 안 보낸 알림(`reminders`)은 취소 |
| `DELETE /senior/todos/{todo_id}/completions/{날짜}?user_id=` | 앱 (T2) | 끝냄 되돌리기 (오늘 회차만) |
| `GET /health` | Render | 살아 있는지 |
| `GET /docs` | 사람 | FastAPI가 만드는 API 문서 |

- 날짜·시각은 **그 어르신의 시간대**(`users.timezone`)로 셈하고, 응답 시각에도 그 시간대 오프셋을 붙입니다 (`2026-12-03T15:30:00+09:00`)
- 오류는 명세 공통 형식 `{"error": {"code", "message"}}`. 형식 오류는 FastAPI 기본(422)이 아니라 명세대로 `400 INVALID_REQUEST`
- 할 일 API는 **어르신 계정(`role: "senior"`)만** 씁니다. 보호자 `user_id`(시드 `u_789`)면 `403 NOT_SENIOR` (등록·목록·끝냄·되돌리기 모두)
- ID는 DB 숫자에 접두어: 사용자 `u_123`, 할 일 `t_1` (`docs/db/schema.sql` 규칙)

### mock과 다른 점
- 저장이 DB라 **껐다 켜도 남습니다**. 할 일 ID는 `t_001`이 아니라 `t_1`처럼 DB 번호입니다
- 명세 1 응답의 `reminder`는 아직 항상 `false`입니다. 알림 줄(`reminders`)을 만드는 것은 #47이라서, 그 전까지 A가 "알림 맞춰 드렸어요"라고 말하지 않게
- 끝냄의 `request_id`는 형식만 봅니다. `todo_completions`에 `request_id` 칸이 없어서, 같은 회차를 두 번 보내면 DB UNIQUE로 처음 기록이 돌아옵니다 (결과는 mock과 같음, #85)
- mock 전용 헤더(`X-Mock-Fail`, `X-Mock-Delay`)와 확인용 `GET /todos`는 없습니다

## 설정 (환경 변수)

| 변수 | 뜻 |
| --- | --- |
| `DATABASE_URL` | PostgreSQL 주소. 필수 |
| `CONNECT_ENV` | `dev`면 로컬 개발. 기본(`prod`)은 아래 두 줄을 지킴 |
| `B_SERVER_KEY` | A → B 서버끼리 키 (`Authorization: Bearer …`). `prod`에서는 없으면 켜지지 않음 |
| `CORS_ORIGINS` | 웹으로 띄운 앱 주소 (쉼표로 여럿). 기본 `http://localhost:8081` |

**로그인(#4) 전이라 앱 API는 `CONNECT_ENV=dev`에서만 열립니다.** 지금은 `user_id`를 그대로 믿어서, 배포한 서버에서 열면 누구나 남의 할 일을 보고 끝낼 수 있기 때문입니다. `prod`에서는 `401 UNAUTHORIZED`이고, Supabase Auth 토큰 확인을 붙이면 엽니다 (`connect/main.py` `app_user_ref`).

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

- 앱: `app/.env.local`에 `EXPO_PUBLIC_TODO_URL=http://127.0.0.1:8100` (나머지는 mock 그대로). 웹 앱을 8081이 아닌 포트로 띄우면 `CORS_ORIGINS`에 그 주소를 넣습니다
- A: `python -m companion.api_server --todos-url http://127.0.0.1:8100`. **A는 아직 서버 키를 보내지 않아서** `CONNECT_ENV=dev`(키 없음)에서만 붙습니다. A가 FastAPI로 옮길 때(tech-stack 7장 3번) `Authorization: Bearer`를 같이 붙이면 됩니다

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
    todos.py     할 일 규칙: 명세 1 검사·등록, 회차 펼치기, 끝냄·되돌리기
    users.py     사용자·시간대·time_hint 기본 시각 읽기
    config.py    환경 변수
    errors.py    명세 공통 에러 형식
    ids.py       "u_123" ↔ 123
  db/seed_demo.sql   로컬·시연 사용자
  tests/
```

## 다음에 할 것

- [ ] 로그인(#4): Supabase Auth 토큰 확인 → 앱 API를 배포에서도 열기
- [ ] 할 일 상세·손으로 추가·고치기·지우기 (`docs/screens/senior-todos.md` "B 서버에 필요한 것")
- [ ] 알림 예약·보내기 (#47): 등록할 때 `reminders` 줄 만들기, B 서버 안 스레드로 보내기 (tech-stack 3장)
- [ ] 명세 3·4·6·7 (하루 요약·긴급 알림·사용량·사용자)을 mock에서 옮기기
- [ ] Supabase 프로젝트에 붙이기, Render 배포 (`render.yaml`, tech-stack 7장 4번)
- [ ] 스키마를 바꿀 때는 `server-b/migrations/`에 SQL 파일을 차례로 쌓기 (tech-stack 4장)
