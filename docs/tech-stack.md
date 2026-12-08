# 기술 스택 (#1)

> 상태: **앱은 확정** (React Native + Expo, 2026-12-02), **STT·TTS·LLM 확정** (2026-12-05, A 확인). **나머지는 B 제안**이고, A 의견을 받아 하나씩 정합니다. 정해진 줄은 "확정"으로 바꾸고 #68 "1. 기술 스택"에 결정을 남깁니다.
> 조사 근거: [B 영역 기술 후보](research/b-stack.md), [STT·TTS·LLM 비교](research/voice-stack.md). 버전·리전은 2026-12-02에 확인했습니다.

## 고르는 기준: 2인 팀이 쉽게 쓸 수 있는 것

회의가 계속 밀려서 B가 먼저 제안합니다. 기준은 하나입니다. **서버를 직접 관리하지 않고, 이미 만든 코드를 버리지 않는 것.**

- 서버 컴퓨터를 직접 띄우고 관리하지 않음 → GitHub에 올리면 배포되는 서비스
- A가 만든 Python 코드(#72~#81, 테스트 300개 넘음)와 B mock을 그대로 살림
- 로그인·DB·푸시·결제처럼 남들이 다 만드는 것은 맡김
- 민감정보(대화·건강)를 저장하는 DB는 국내 리전

## 한눈에 보기

| 영역 | 선택 (상태) | 한 줄 이유 |
| --- | --- | --- |
| 앱 | **React Native + Expo** (TypeScript, Expo SDK 58) — **확정** | Windows에서도 iOS 빌드(EAS Build), 스토어 심사 없이 문구 고치기(EAS Update) |
| 서버 | **Python 3.13 + FastAPI** — 제안 | A 코드가 이미 Python. 요청 검사·API 문서가 자동 |
| 서버 배포 | **Render** (싱가포르) — 제안 | GitHub에 올리면 배포. 웹 서버·백그라운드 작업·정해진 시각 작업을 한곳에서 |
| DB | **Supabase PostgreSQL** (서울 `ap-northeast-2`) — 제안 | 지금 스키마(`docs/db/schema.sql`)를 그대로 넣음. 관리 화면에서 표를 바로 봄 |
| 로그인 | **Supabase Auth** (카카오, Apple) — 제안 | 소셜 로그인을 직접 만들지 않음. 서버는 토큰만 확인 |
| 푸시 | **Expo Push** — 제안 | 서버에서 HTTP 요청 한 번. 긴급/일반 채널 구분 지원 |
| 인앱결제 | **RevenueCat** — 제안 | 두 스토어를 한 API로. 월 매출 $2,500까지 무료 |
| LLM | 대화·추출·감지 **Claude Haiku 5.5**, 하루 요약 **Claude Sonnet 5.5** — **확정** | A 벤치 결론 그대로 (voice-stack.md 4장) |
| STT·TTS | **기기 내장** (MVP) — **확정** | 무료, 설치 없음. 클라우드를 붙이면 대화 원가가 4~16배 (voice-stack.md 6장). 어르신 녹음으로 비교한 뒤 바꿀지 정함 |
| 알림톡 | MVP 이후 (솔라피) | 2026-11-24 합의 |

## 1. 앱: React Native + Expo (확정)

b-stack.md 0장 비교 그대로입니다.

- **A가 Windows에서도 iOS 빌드를 만들 수 있습니다** (EAS Build가 Expo의 Mac에서 빌드). Flutter면 iOS 빌드가 B의 Mac 한 대에 몰립니다
- 어르신 베타 중 문구·버튼을 자주 고칠 때 **EAS Update로 스토어 심사 없이** 고칩니다
- 푸시(`expo-notifications`), TTS(`expo-speech`), 결제(RevenueCat `react-native-purchases`)가 Expo에서 바로 됩니다
- 개발은 Expo Go가 아니라 **development build**로 합니다 (푸시·결제·음성 인식이 development build에서만 제대로 됨)
- 화면 이동은 **Expo Router** (폴더 = 화면), 언어는 **TypeScript**
- 폴더: `app/` (CI의 `app` 검사 자리가 이미 있음)

## 2. 서버: Python 3.13 + FastAPI, A·B 따로 두 개

```
            ┌──────────── 어르신·보호자 앱 (Expo) ────────────┐
            │ 대화·추천                         할 일·보호자·모임·구독 │
            ▼                                                  ▼
   A 서버 (companion, FastAPI) ── 명세 1~7 (HTTP) ──▶ B 서버 (connect, FastAPI)
            │                                                  │
            │                         B 작업 (worker: 알림 예약·재알림·푸시)
            ▼                                                  ▼
            └──────────────── Supabase PostgreSQL (서울) ───────┘
                              A는 companion 스키마, B는 public 스키마
```

- **같은 저장소, 같은 언어, 서버는 둘**: `server/`(A, 지금 그대로), `server-b/`(B, 새로). 연결 지점 명세가 이미 HTTP라 A 코드의 B 호출(`b_http.py`, 각 `b_client.py`)을 바꿀 것이 없습니다. B가 멈춰도 A 대화는 계속된다는 명세 규칙도 그대로 지켜집니다
- **FastAPI를 쓰는 이유**: A의 지금 HTTP 서버(`api_server.py`, 표준 라이브러리)를 옮기기 쉽고, 요청 본문 검사(Pydantic)와 API 문서(`/docs`)가 저절로 생겨서 앱을 만들 때 그대로 봅니다
- **A ↔ B 서버 사이 인증**: 서버끼리만 아는 키를 `Authorization: Bearer …`로 보냄 (Render 환경 변수). 명세 공통 규칙에 한 줄 더합니다
- **앱 ↔ 서버 인증**: 앱은 Supabase Auth 토큰을 보내고, A·B 서버는 그 토큰(JWT)만 확인합니다
- **A의 대화 기록과 재전송할 것들(4-1·4-2·6-2)**: 지금은 로컬 파일과 메모리에 있습니다. 대화 기록은 `.conversations/`, B에 못 보낸 6-2는 파일 큐(`RecordQueue`, `--queue-dir ../.queue`), 못 보낸 4-1·4-2(긴급 알림)는 `SafetyFlow.flush()`가 **메모리**에 들고 다시 보냅니다 (#79). Render는 배포·재시작마다 디스크를 지우고, 메모리에 든 것은 A가 다시 켜지기만 해도 사라져서, 그대로 두면 B 장애 중에 쌓인 기록과 긴급 알림이 사라집니다 (명세 6은 큐를 "A 서버에 두어 다시 켜도 남게" 함). 그래서 **대화 기록과 재전송할 것들(4-1·4-2·6-2)을 같은 Supabase의 A 전용 `companion` 스키마로 옮깁니다** (B는 읽지 않음). **A 결정** (#82 A 리뷰, #82 A 재리뷰) → `DATABASE_URL`을 주면 셋 다 `companion` 스키마에 둡니다 (#18, [server/README.md "저장"](../server/README.md#저장-18)). 메모리에만 있던 4-1·4-2도 이제 서버를 다시 켜면 넘겨받아 보냅니다
- 검사: `ruff` + `pytest` (A가 이미 씀). CI `server` 검사 자리를 이걸로 채웁니다
- **CI가 `server-b/`를 보게 하기**: 지금 `.github/workflows/ci.yml`의 경로 필터는 `server/**`만이라, `server-b/`만 바꾼 PR은 검사를 건너뛰고 `ci-ok`는 건너뛴 것을 통과로 봅니다. 그대로 `main`에 머지되면 Render가 자동 배포합니다. `server-b/`를 만드는 첫 PR에서 필터에 `server-b/**`와 `server-b` 검사를 같이 넣습니다 (7장 1주차)

## 3. 서버 배포: Render

| 할 일 | Render에서 |
| --- | --- |
| A 서버, B 서버 | Web Service 두 개 (GitHub `main`에 머지하면 자동 배포) |
| 복약·할 일 알림, 긴급 알림 5분 재알림, 방해 금지 뒤 보내기 | 시연까지는 **B 서버 안의 스레드**(A의 재전송 스레드처럼). 사용자가 늘면 B **Background Worker**로 뺌. 어느 쪽이든 DB의 `reminders`·`notification_deliveries`를 보고 보냄 |
| A의 못 보낸 알림 다시 보내기 (30초마다) | A 서버 안의 스레드 그대로 (#79). 큐는 `companion` 스키마 (2장) |
| 하루 요약 만들기 | **Cron Job** (A). 따로 뜨는 컴퓨터라 웹 서비스 디스크를 못 봅니다. 그래서 **대화 기록을 `companion` 스키마로 옮긴 다음에** 켭니다 (순서: 스키마 → cron, 7장) |
| 하루 요약 보내기 | B. 어르신마다 `user_preferences.report_send_time`이 달라서(명세 7), A가 미리 만들어 보내 두면 B가 그 시각에 보호자에게 보냅니다 |

- **요약 만드는 시각** (A 제안 반영): 21:00 고정 cron 하나로 만들면 보내는 건 늘 21시 넘어서이고, 21시보다 이른 `report_send_time`은 못 맞춥니다. **만들기는 미리, 보내기는 B가 `report_send_time`에** 합니다. cron을 언제 몇 번 돌릴지(예: 하루 한 번 20:30, 또는 매시 30분에 다음 한 시간 안에 보낼 사람만)는 A가 정합니다. Render cron 시각은 UTC입니다 (20:30 KST = `30 11 * * *`)

- 서버 컴퓨터·HTTPS 인증서·재시작을 Render가 맡습니다. 설정은 저장소의 `render.yaml` 한 파일에 둡니다
- **서울 리전이 없어서 싱가포르**를 씁니다 (DB는 서울). 서버가 대화 내용을 처리하는 곳이 국외라, Claude API(미국)와 함께 **개인정보 처리방침에 국외 이전**으로 적어야 합니다 (어차피 Claude API 때문에 필요)
- **요금 (2026-12-03 Render 요금표·문서 확인, #82 A 리뷰)**
  - 무료는 **Web Service만** 있습니다. **Background Worker·Cron Job은 무료가 없습니다** (Worker 최소 $7/월, Cron은 최소 $0.00016/분이라 하루 몇 분이면 월 1달러도 안 됨)
  - 무료 Web Service는 **15분 동안 요청이 없으면 잠들고, 다음 요청에 깨는 데 약 1분**이 걸립니다. A의 음성 중 B 호출은 최대 약 7초라(#72·#75) 응급 문장 → `POST /alerts`가 시간 초과로 끝나고 보호자 푸시가 늦습니다. A가 잠들면 A의 30초 재전송 스레드도 멈춥니다
  - 그래서 **긴급 알림을 보여 주는 시연과 베타는 A·B 두 서버 모두 잠들지 않는 유료(Starter, 각 $7/월)**로 합니다. 알림 작업은 B 서버 안 스레드로 두면 Worker 요금이 없어서 시연 때 약 **월 $14 + cron 몇 센트**입니다
  - 혼자 개발할 때만 무료로 써도 됩니다 (첫 요청이 1분 늦는 것을 알고 씀)

## 4. DB: Supabase PostgreSQL (서울)

- `docs/db/schema.sql`을 **그대로** 넣습니다. PostgreSQL 15 이상이 필요하고(`NULLS NOT DISTINCT`), DB README의 2차 리뷰 확인은 19.0, #76·#77 반영분은 로컬 18.4에서 다시 넣어 확인했습니다. Supabase 새 프로젝트의 PostgreSQL 버전도 15 이상이면 됩니다. 바꿀 때는 `server-b/migrations/`에 SQL 파일을 차례로 쌓습니다
- 관리 화면(Table Editor)에서 표를 바로 보고 고칠 수 있어서 시연 데이터 넣기가 쉽습니다
- 모임 위치 찾기(#54)에 필요한 PostGIS도 켜기만 하면 됩니다
- 앱이 DB에 **직접 붙지 않습니다**. 앱은 A·B 서버만 부르고, 서버가 DB를 씁니다 (공유 범위·동의 규칙을 서버 한곳에서 지키려고)

## 5. 로그인: Supabase Auth (카카오, Apple)

- 어르신·보호자 모두 **카카오**로, iPhone은 스토어 규칙상 **Apple 로그인**도 둡니다
- 가입하면 Supabase가 사용자 ID를 만들고, B가 `users` 행을 만들어 이어 붙입니다. 이어 붙이는 곳은 지금 스키마의 `auth_identities`에 `provider`를 하나 더하거나(`supabase`), 카카오·Apple ID를 그대로 넣는 쪽 중 B가 뼈대를 만들며 정합니다
- **첫 주에 확인할 위험**: Supabase의 카카오 로그인은 웹 로그인 창 방식이라 카카오톡 앱으로 바로 로그인하는 것보다 한 단계 깁니다. development build에서 먼저 해 보고, 어르신에게 어려우면 카카오 SDK로 받은 ID 토큰을 Supabase에 넘기는 방식(`signInWithIdToken`)으로 바꿉니다
  - 이 대비책도 쉽지 않습니다: b-stack.md 0장대로 **카카오 공식 React Native SDK가 없어서** 비공식 라이브러리나 네이티브 코드(Expo config plugin)가 필요합니다. 카카오 개발자 콘솔에서 OpenID Connect를 켜고 `openid` 범위를 받아야 ID 토큰이 나옵니다
  - **이메일 동의**: Supabase 문서상 카카오 `account_email` 동의 항목은 **비즈 앱**(사업자 정보 등록)만 쓸 수 있습니다. 비즈 앱이 아니면 `account_email`을 빼고 Supabase 카카오 설정의 **"Allow users without an email"**을 켭니다. 우리는 이메일을 쓰지 않아서 이쪽으로 갑니다 (7장 1주차에 확인)

## 6. 푸시·결제·음성

- **푸시: Expo Push**. 앱은 처음 켤 때 Android 채널 둘(긴급/일반)을 만들고 iOS time-sensitive를 켭니다 (b-stack.md 2장)
- **결제: RevenueCat**. 웹훅을 B 서버가 받아 `subscriptions`를 고칩니다 (#60). 보호자가 대신 결제하는 흐름에도 맞음
- **LLM: Claude API 직접 (확정 2026-12-05)**. Haiku 5.5(대화·할 일 추출·사기 감지·관심사·추천), Sonnet 5.5(하루 요약). 실제 앱으로 잰 원가는 어르신 1명 한 달 약 $1 (voice-stack.md 6장)
- **STT·TTS: 기기 내장 (확정 2026-12-05)**. TTS는 `expo-speech`(말하기 속도 조절 가능), STT는 기기 음성 인식을 쓰는 Expo 모듈. 앱이 글자로 바꿔서 A의 `POST /conversation/turns`(#79)에 보내므로 **A 서버는 소리를 다루지 않습니다**. 어르신 녹음 10개로 CLOVA·리턴제로와 비교한 뒤(voice-stack.md 5장) 바꿀지 정합니다

## 7. 첫 주에 할 일

| 순서 | 누가 | 할 일 |
| --- | --- | --- |
| 1 | B | Supabase 프로젝트(서울) 만들고 `schema.sql` 넣기, 두 사람 초대 |
| 2 | B | `server-b/` FastAPI 뼈대 + 할 일 API(#44)를 mock 대신 실제 DB로. **같은 PR에서 CI 경로 필터에 `server-b/**`와 검사 더하기** (2장) |
| 3 | A | `api_server.py`를 FastAPI로 옮기기, **대화 기록과 재전송할 것들(4-1·4-2·6-2)을 `companion` 스키마로** (2장) |
| 4 | A·B | Render에 두 서버 올리기 (`render.yaml`, 시연용은 Starter), 서버 사이 키 |
| 5 | A | 3번 뒤에 하루 요약 Cron Job 켜기 (스키마 → cron 순서, 3장) |
| 6 | B | `app/` Expo 뼈대 + development build, 카카오 로그인·푸시 채널 시험. 카카오 비즈 앱 여부·"Allow users without an email"·OpenID Connect 확인 (5장 위험) |
| 7 | A | 기기 STT → `POST /conversation/turns` → TTS를 앱에 붙이기 |

첫 시연 목표("말로 할 일 등록 → 보호자가 요약 받기")에 필요한 것만 위 순서로 하고, 결제·모임은 그 뒤에 합니다.

## 출처 (2026-12-02 확인)

- [Supabase: Available regions](https://supabase.com/docs/guides/platform/regions) (Northeast Asia, Seoul `ap-northeast-2`)
- [Supabase: Login with Kakao](https://supabase.com/docs/guides/auth/social-login/auth-kakao)
- [Expo SDK 58 changelog](https://expo.dev/changelog/sdk-58) (React Native 0.88)
- [Render: Regions](https://render.com/docs/regions), [Render: Cron jobs](https://render.com/docs/cronjobs), [Render: Pricing](https://render.com/pricing), [Render: Free instances](https://render.com/docs/free) (2026-12-03 확인: Worker·Cron 무료 없음, 무료 웹은 15분 뒤 잠들고 깨는 데 약 1분)
- 푸시·결제·앱 프레임워크 출처는 [b-stack.md](research/b-stack.md), LLM·STT·TTS는 [voice-stack.md](research/voice-stack.md)
