# 기술 스택 (#1)

> 상태: **앱은 확정** (React Native + Expo, 2026-12-02). **나머지는 B 제안**이고, A 의견을 받아 하나씩 정합니다. 정해진 줄은 "확정"으로 바꾸고 #68 "1. 기술 스택"에 결정을 남깁니다.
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
| LLM | 대화·추출·감지 **Claude Haiku 5.5**, 하루 요약 **Claude Sonnet 5.5** | A 벤치 결론 그대로 (voice-stack.md 4장) |
| STT·TTS | **기기 내장** (MVP) | 무료, 설치 없음. 어르신 녹음으로 비교한 뒤 바꿀지 정함 |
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
- **A의 대화 기록**: 지금은 JSON 파일(`.conversations/`)인데, Render는 서버를 다시 띄우면 파일이 사라집니다. 같은 Supabase에 A 전용 `companion` 스키마를 두는 것을 제안합니다 (B는 읽지 않음). A가 정해 주세요
- 검사: `ruff` + `pytest` (A가 이미 씀). CI `server` 검사 자리를 이걸로 채웁니다

## 3. 서버 배포: Render

| 할 일 | Render에서 |
| --- | --- |
| A 서버, B 서버 | Web Service 두 개 (GitHub `main`에 머지하면 자동 배포) |
| 복약·할 일 알림, 긴급 알림 5분 재알림, 방해 금지 뒤 보내기 | B **Background Worker** 하나 (DB의 `reminders`·`notification_deliveries`를 보고 보냄) |
| A의 못 보낸 알림 다시 보내기 (30초마다) | A 서버 안의 스레드 그대로 (#79) |
| 하루 요약 배치 | **Cron Job** (A). Render 시각은 UTC라 21:00 KST는 `0 12 * * *` |

- 서버 컴퓨터·HTTPS 인증서·재시작을 Render가 맡습니다. 설정은 저장소의 `render.yaml` 한 파일에 둡니다
- **서울 리전이 없어서 싱가포르**를 씁니다 (DB는 서울). 서버가 대화 내용을 처리하는 곳이 국외라, Claude API(미국)와 함께 **개인정보 처리방침에 국외 이전**으로 적어야 합니다 (어차피 Claude API 때문에 필요)
- 시연 전까지는 무료·최소 요금제로 충분합니다. 베타 때 서버가 잠들지 않는 요금제로 올립니다 (긴급 알림은 바로 가야 함)

## 4. DB: Supabase PostgreSQL (서울)

- `docs/db/schema.sql`을 **그대로** 넣습니다 (B가 로컬 PostgreSQL 18로 확인함). 바꿀 때는 `server-b/migrations/`에 SQL 파일을 차례로 쌓습니다
- 관리 화면(Table Editor)에서 표를 바로 보고 고칠 수 있어서 시연 데이터 넣기가 쉽습니다
- 모임 위치 찾기(#54)에 필요한 PostGIS도 켜기만 하면 됩니다
- 앱이 DB에 **직접 붙지 않습니다**. 앱은 A·B 서버만 부르고, 서버가 DB를 씁니다 (공유 범위·동의 규칙을 서버 한곳에서 지키려고)

## 5. 로그인: Supabase Auth (카카오, Apple)

- 어르신·보호자 모두 **카카오**로, iPhone은 스토어 규칙상 **Apple 로그인**도 둡니다
- 가입하면 Supabase가 사용자 ID를 만들고, B가 `users` 행을 만들어 이어 붙입니다. 이어 붙이는 곳은 지금 스키마의 `auth_identities`에 `provider`를 하나 더하거나(`supabase`), 카카오·Apple ID를 그대로 넣는 쪽 중 B가 뼈대를 만들며 정합니다
- **첫 주에 확인할 위험**: Supabase의 카카오 로그인은 웹 로그인 창 방식이라 카카오톡 앱으로 바로 로그인하는 것보다 한 단계 깁니다. development build에서 먼저 해 보고, 어르신에게 어려우면 카카오 SDK로 받은 토큰을 Supabase에 넘기는 방식(`signInWithIdToken`)으로 바꿉니다

## 6. 푸시·결제·음성

- **푸시: Expo Push**. 앱은 처음 켤 때 Android 채널 둘(긴급/일반)을 만들고 iOS time-sensitive를 켭니다 (b-stack.md 2장)
- **결제: RevenueCat**. 웹훅을 B 서버가 받아 `subscriptions`를 고칩니다 (#60). 보호자가 대신 결제하는 흐름에도 맞음
- **LLM: Claude API 직접**. Haiku 5.5(대화·할 일 추출·사기 감지·관심사·추천), Sonnet 5.5(하루 요약). A가 정한 그대로
- **STT·TTS: 기기 내장**. TTS는 `expo-speech`(말하기 속도 조절 가능), STT는 기기 음성 인식을 쓰는 Expo 모듈. 앱이 글자로 바꿔서 A의 `POST /conversation/turns`(#79)에 보내므로 **A 서버는 소리를 다루지 않습니다**. 어르신 녹음 10개로 CLOVA·리턴제로와 비교한 뒤(voice-stack.md 5장) 바꿀지 정합니다

## 7. 첫 주에 할 일

| 순서 | 누가 | 할 일 |
| --- | --- | --- |
| 1 | B | Supabase 프로젝트(서울) 만들고 `schema.sql` 넣기, 두 사람 초대 |
| 2 | B | `server-b/` FastAPI 뼈대 + 할 일 API(#44)를 mock 대신 실제 DB로 |
| 3 | A | `api_server.py`를 FastAPI로 옮기기, 대화 기록 저장 곳 정하기 |
| 4 | A·B | Render에 두 서버 올리기 (`render.yaml`), 서버 사이 키 |
| 5 | B | `app/` Expo 뼈대 + development build, 카카오 로그인·푸시 채널 시험 (5장 위험) |
| 6 | A | 기기 STT → `POST /conversation/turns` → TTS를 앱에 붙이기 |

첫 시연 목표("말로 할 일 등록 → 보호자가 요약 받기")에 필요한 것만 위 순서로 하고, 결제·모임은 그 뒤에 합니다.

## 출처 (2026-12-02 확인)

- [Supabase: Available regions](https://supabase.com/docs/guides/platform/regions) (Northeast Asia, Seoul `ap-northeast-2`)
- [Supabase: Login with Kakao](https://supabase.com/docs/guides/auth/social-login/auth-kakao)
- [Expo SDK 58 changelog](https://expo.dev/changelog/sdk-58) (React Native 0.88)
- [Render: Regions](https://render.com/docs/regions), [Render: Cron jobs](https://render.com/docs/cronjobs)
- 푸시·결제·앱 프레임워크 출처는 [b-stack.md](research/b-stack.md), LLM·STT·TTS는 [voice-stack.md](research/voice-stack.md)
