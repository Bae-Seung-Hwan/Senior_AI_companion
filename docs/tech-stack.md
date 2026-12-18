# 기술 스택 (#1)

> 상태: **앱은 확정** (React Native + Expo, 2026-12-02), **STT·TTS·LLM 확정** (2026-12-05, A 확인). **나머지는 B 제안**이고, A 의견을 받아 하나씩 정합니다. 정해진 줄은 "확정"으로 바꾸고 #68 "1. 기술 스택"에 결정을 남깁니다.
> 조사 근거: [B 영역 기술 후보](research/b-stack.md), [STT·TTS·LLM 비교](research/voice-stack.md). 버전·리전은 2026-12-02에 확인했습니다.

## 고르는 기준: 2인 팀이 쉽게 쓸 수 있는 것

회의가 계속 밀려서 B가 먼저 제안합니다. 기준은 하나입니다. **서버 운영 부담을 줄이면서 이미 만든 코드를 살리는 것.**

- 서버 컴퓨터는 되도록 적게 관리함 → 학교가 운영하는 VM에 올리고 재시작은 systemd에 맡김. OS 업데이트·디스크·로그는 팀에서 관리함 (3장, 처음에는 GitHub에 올리면 배포되는 Render를 제안했음)
- A가 만든 Python 코드(#72~#81, 테스트 300개 넘음)와 B mock을 그대로 살림
- 로그인·DB·푸시·결제처럼 남들이 다 만드는 것은 맡김
- 민감정보(대화·건강)를 저장하는 DB는 국내 리전

## 한눈에 보기

| 영역 | 선택 (상태) | 한 줄 이유 |
| --- | --- | --- |
| 앱 | **React Native + Expo** (TypeScript, Expo SDK 58) — **확정** | Windows에서도 iOS 빌드(EAS Build), 스토어 심사 없이 문구 고치기(EAS Update) |
| 서버 | **Python 3.13 + FastAPI** — 제안 | A 코드가 이미 Python. 요청 검사·API 문서가 자동 |
| 서버 배포 | **동아 클라우드 VM** (학교, 국내) — 제안 (Render에서 바꿈) | 무료, HTTPS 주소 자동, 잠들지 않음. 서버가 국내라 국외 이전에서 빠짐 |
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
- **FastAPI를 쓰는 이유**: A와 B 모두 요청 본문을 Pydantic으로 검사하고, 앱 개발 중에는 `/docs`에서 API를 확인할 수 있습니다 (A는 `--docs`로 켬).
- **A ↔ B 서버 사이 인증**: 서버끼리만 아는 키를 `Authorization: Bearer …`로 보냄 (VM의 `.env`). 명세 공통 규칙에 한 줄 더합니다
- **앱 ↔ 서버 인증**: 앱은 Supabase Auth 토큰(JWT)을 보냅니다. A·B의 토큰 검증과 사용자 ID 확인은 각 앱 API의 공개 배포 선행 작업입니다 (B는 #135, 3장).
- **A의 대화 기록과 재전송할 것들(4-1·4-2·6-2)**: 지금은 로컬 파일과 메모리에 있습니다. 대화 기록은 `.conversations/`, B에 못 보낸 6-2는 파일 큐(`RecordQueue`, `--queue-dir ../.queue`), 못 보낸 4-1·4-2(긴급 알림)는 `SafetyFlow.flush()`가 **메모리**에 들고 다시 보냅니다 (#79). Render였다면 배포·재시작마다 디스크를 지우고(VM 디스크는 남지만 VM을 다시 만들면 사라짐), 메모리에 든 것은 A가 다시 켜지기만 해도 사라져서, 그대로 두면 B 장애 중에 쌓인 기록과 긴급 알림이 사라집니다 (명세 6은 큐를 "A 서버에 두어 다시 켜도 남게" 함). 그래서 **대화 기록과 재전송할 것들(4-1·4-2·6-2)을 같은 Supabase의 A 전용 `companion` 스키마로 옮깁니다** (B는 읽지 않음). **A 결정** (#82 A 리뷰, #82 A 재리뷰) → `DATABASE_URL`을 주면 셋 다 `companion` 스키마에 둡니다 (#18, [server/README.md "저장"](../server/README.md#저장-18)). 메모리에만 있던 4-1·4-2도 이제 서버를 다시 켜면 넘겨받아 보냅니다
- 검사: `ruff` + `pytest` (A가 이미 씀). CI `server` 검사 자리를 이걸로 채웁니다
- **CI의 B 서버 검사**: `.github/workflows/ci.yml`은 이미 `server-b/**` 변경에 `server-b` 검사를 실행합니다. 경로 필터에서 빠져 검사를 건너뛴 변경이 `main`에 머지되면 다음 수동 배포나 추후 Actions 배포에 포함될 수 있습니다.

## 3. 서버 배포: 동아 클라우드 VM (Render에서 바꿈)

학교가 운영하는 [동아 클라우드](https://cloud.dauai.org)(LCCS)에 Ubuntu VM을 만들어 A·B 서버를 올립니다. 처음 제안한 Render는 아래 "바꾼 이유"와 함께 비교로 남깁니다. 안내서(「동아 클라우드 서비스 간단 안내」)로 확인한 것과 아직 확인하지 않은 것을 나눠 적습니다.

**안내서로 확인한 것**

- 계정: `cloud.dauai.org`에서 신청 → 이메일 인증 → 운영자 승인. 메일은 `donga.ac.kr`만 됩니다 (`dau.ac.kr`은 안 됨)
- VM: Ubuntu 24.04 기본, 크기 S(2 vCPU·4GB·디스크 32GB) / M(4·8) / L(8·16). GPU는 따로 승인이라 쓰지 않습니다
- 접속: VM 상세에서 SSH 키를 받아 `ssh -p 2222 <VM>@cloud.dauai.org` (VS Code Remote-SSH)
- 외부 주소: VM 상세의 "웹"에 포트 하나를 적으면 `https://<VM이름>-<ID>.apps.dauai.org`가 그 포트로 연결됩니다. **HTTPS 인증서를 따로 만들 필요가 없습니다**

| 할 일 | 동아 클라우드에서 |
| --- | --- |
| A 서버, B 서버 | **VM 한 대 (S)**에 A(`127.0.0.1:8000`)·B(`127.0.0.1:8100`)와 **Caddy**를 함께 둡니다. VM의 웹 포트는 하나입니다. 아래 공개 조건을 충족하면 Caddy에서 `/a/…` → A, `/b/…` → B로 연결합니다. `handle_path`가 `/a`·`/b`를 떼고 넘기므로, 그때 앱의 서버 주소 환경 변수에는 해당 접두어까지 넣습니다. A의 systemd `EnvironmentFile`은 아래 설정을 사용합니다 |
| 켜 두기·다시 켜기 | **systemd 서비스** (`Restart=always`). 안내서의 `nohup`은 VM을 다시 켜면 사라져서 쓰지 않습니다 |
| 복약·할 일 알림, 긴급 알림 재알림, 요약 보내기 | **B 서버 안의 스레드**에서 처리합니다. 배포 기본값 `B_NOTIFIER=off`에서는 이 스레드가 꺼집니다. 보호자 기기에 푸시를 보내려면 B의 `.env`에 `B_NOTIFIER=expo`를 설정합니다 ([#127](https://github.com/Bae-Seung-Hwan/Senior_AI_companion/pull/127)에서 들어옴) |
| A의 못 보낸 알림 다시 보내기 (30초마다) | A 서버 안의 스레드 그대로 (#79). 큐는 `companion` 스키마 (2장) |
| 하루 요약 만들기 | 같은 VM의 **systemd timer**(또는 cron). 현재 `companion.reports.batch`는 JSON 파일만 받습니다. `DATABASE_URL` 사용 시 대화 기록이 PostgreSQL에 저장되므로 A가 배치에 `companion` 스키마 조회를 추가하고 검증한 뒤 타이머를 켭니다. 배치 서비스의 실행 명령에 `--b-url http://127.0.0.1:8100`을 넘기고, `EnvironmentFile`에 B와 같은 `B_SERVER_KEY`를 설정합니다. `--b-url` 기본값은 리포트 mock(`http://127.0.0.1:8048`)입니다 |
| 배포 | **자동 배포가 없습니다.** `main` 머지 뒤 VM에서 `git pull` → `pip install -r requirements.txt` → B DB에 미적용 마이그레이션 적용 → `systemctl restart`. 마이그레이션에서 오류가 나면 배포를 중단합니다. 시연 전에는 손으로, 자주 바뀌면 GitHub Actions에서 SSH로 같은 명령을 부르는 것을 붙입니다 |
| 비밀값 (`DATABASE_URL`, `AUTH_JWKS_URL`, 서버 사이 키) | VM의 `.env` (systemd `EnvironmentFile`)에 둡니다. Expo 프로젝트에서 [Push Security](https://docs.expo.dev/push-notifications/sending-notifications/#additional-security)를 켰다면 B의 `.env`에 `EXPO_ACCESS_TOKEN`도 설정합니다. 비밀값은 저장소에 올리지 않습니다 |

**A의 systemd `EnvironmentFile` 설정**

```dotenv
PORT=8000
B_TODOS_URL=http://127.0.0.1:8100
B_ALERTS_URL=http://127.0.0.1:8100
B_USERS_URL=http://127.0.0.1:8100
B_INTERESTS_URL=http://127.0.0.1:8100
B_MEETUPS_URL=http://127.0.0.1:8100
```

다섯 B 주소의 코드 기본값은 개발용 mock 포트입니다. A·B의 `EnvironmentFile`에는 같은 `B_SERVER_KEY`를 설정합니다. B의 모임 API(명세 5)는 구현이 들어간 뒤 같은 주소에서 사용할 수 있습니다.

- **B DB 마이그레이션**: B 시작 시에는 DB 스키마를 적용하지 않습니다. 기존 DB는 저장소 루트에서 아직 적용하지 않은 [`server-b/migrations/`](../server-b/migrations) SQL 파일만 번호순으로 `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f "$migration"`로 적용합니다. `migration`에는 적용할 SQL 파일 경로를, `DATABASE_URL`에는 B의 운영 DB 접속 주소를 넣습니다. 모든 파일이 성공한 뒤 서비스를 재시작합니다. 새 DB는 [`docs/db/schema.sql`](db/schema.sql)로 초기화합니다. [B 서버 DB 설정](../server-b/README.md)
- **Caddy 수신 포트**: `apps.dauai.org` 앞단에서 TLS를 종료하고 VM의 웹 포트로 HTTP 요청을 전달합니다. Caddyfile 사이트 주소는 학교 화면에 등록한 웹 포트에 맞춰 `http://:8080`처럼 씁니다 (8080은 예시). 인증서 관리는 학교 앞단에서 처리합니다. [Caddy 사이트 주소 설정](https://caddyserver.com/docs/caddyfile/concepts#addresses)
- **A 공개 조건**: A는 기본적으로 루프백에서만 수신하며 앱 요청을 인증하지 않습니다. A가 Supabase JWT를 검증하고 요청의 사용자 ID가 토큰의 사용자와 일치하는지 확인할 때까지 A를 루프백에 두고 Caddy의 공개 `/a/` 라우트를 연결하지 않습니다.
- **B 공개 조건**: VM에서는 `CONNECT_ENV=prod`(기본값)와 `B_SERVER_KEY`를 설정하고 `uvicorn connect.main:app --host 127.0.0.1 --port 8100`으로 실행합니다. `app_user_ref`를 사용하는 앱 API는 prod에서 유효한 앱 로그인 토큰이 없으면 401을 반환합니다. `dev`는 요청의 `user_id`를 그대로 사용하므로 로컬 개발에서만 씁니다. Caddy의 공개 `/b/` 라우트와 앱의 B 연결은 #135(앱 로그인 JWT 확인)가 병합된 뒤 엽니다. 이때 B의 `.env`에 `AUTH_JWKS_URL`(`https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`)을 설정해야 하며, 없으면 prod의 앱 API는 모두 401입니다. 그 전까지 B는 루프백에 둡니다. A와 배치는 계속 루프백으로 B를 호출합니다.
- **API 문서**: A는 로컬에서 `--docs`로 확인합니다. B는 기본으로 `/docs`, `/redoc`, `/openapi.json`을 제공하므로 이 경로는 루프백에서 확인합니다. B 앱 API를 공개할 때도 Caddy는 앱 경로만 프록시해 `/b/docs`, `/b/docs/oauth2-redirect`, `/b/redoc`, `/b/openapi.json`에 대해 404를 반환하도록 확인합니다.
- **요약 만드는 시각** (A 제안 반영): 만들기는 미리, 보내기는 B가 `report_send_time`에 합니다. 언제 몇 번 만들지는 A가 정합니다. VM 시간대를 `Asia/Seoul`로 두면 timer 시각을 KST로 적습니다 (Render cron은 UTC였음)
- **바꾼 이유**
  - **요금 0원**: Render는 잠들지 않게 하려면 A·B 각 Starter $7/월(약 월 $14)이었습니다. VM은 잠들지 않아서 긴급 알림 시간 초과 문제(무료 Render는 15분 뒤 잠들고 깨는 데 약 1분)도 없습니다
  - **서버가 국내**: Render는 서울 리전이 없어 싱가포르였습니다. VM은 학교(국내)라 서버 쪽 국외 이전이 빠집니다. Claude API(미국)는 그대로 국외 이전으로 적어야 합니다
  - **DB와 가까움**: Supabase가 서울이라 A의 왕복(싱가포르–서울 70~80ms)이 줄어듭니다 (재어 보지 않음)
- **대신 생기는 일**: OS 업데이트·디스크·로그를 우리가 봅니다. 자동 배포가 없습니다. 학교 서비스라 점검·종료 일정에 따릅니다
- **VM 한 대로 하는 대가**: S(2 vCPU·4GB)에 두 서버가 같이 돌아서 한쪽이 메모리를 다 쓰면 다른 쪽도 느려집니다 (시연 규모면 충분하다고 봄). 두 사람이 같은 VM에 들어가므로 VM 사용자 계정을 하나 더 만들거나 SSH 키를 나눕니다.
- **확인한 것**: `apps.dauai.org` 주소는 학교 밖에서도 열립니다 (2026-12-15 B 확인).
- **아직 확인하지 않은 것** (VM을 만들고 확인)
  1. 요청 크기·시간 제한 (WebSocket은 지금 필요 없음)
  2. VM에서 실제 `DATABASE_URL`의 Supabase 호스트와 포트로 DB 쿼리가 되는지 확인합니다. 공유 풀러는 대시보드 Connect에서 받은 호스트로 transaction 모드(IPv4, 6543) 또는 session 모드(IPv4, 5432)를 확인합니다. 직접 연결 호스트(5432)는 IPv4 애드온이 없으면 IPv6가 필요합니다. Claude API와 Expo Push 연결도 확인합니다. [Supabase 연결 안내](https://supabase.com/docs/guides/database/connecting-to-postgres)
  3. VM 사용 기간·점검 일정·학교 정책이 시연·베타 일정과 맞는지
  4. Ubuntu 24.04 기본 Python은 3.12라 3.13은 `uv`나 deadsnakes로 설치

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
| 2 | B | `server-b/` FastAPI 뼈대 + 할 일 API(#44)를 mock 대신 실제 DB로. CI의 `server-b` 검사도 확인 (2장) |
| 3 | A | `api_server.py`를 FastAPI로 옮기기, **대화 기록과 재전송할 것들(4-1·4-2·6-2)을 `companion` 스키마로** (2장) |
| 4 | A·B | 동아 클라우드 VM 한 대에 A·B 서버와 Caddy 올리기 (systemd, 서버 사이 키). 공개 `/a/`·`/b/`는 각 서버의 JWT 및 사용자 ID 검증을 배포한 뒤 연결 (B는 #135 병합 및 `AUTH_JWKS_URL` 설정 뒤, 3장) |
| 5 | A | 3번 뒤에 요약 배치에 `companion` DB 입력을 추가하고, PostgreSQL 기록으로 요약 생성을 검증한 뒤 VM에서 timer 켜기 (3장) |
| 6 | B | `app/` Expo 뼈대 + development build, 카카오 로그인·푸시 채널 시험. 카카오 비즈 앱 여부·"Allow users without an email"·OpenID Connect 확인 (5장 위험) |
| 7 | A | 기기 STT → `POST /conversation/turns` → TTS를 앱에 붙이기 |

첫 시연 목표("말로 할 일 등록 → 보호자가 요약 받기")에 필요한 것만 위 순서로 하고, 결제·모임은 그 뒤에 합니다.

## 출처 (2026-12-02 확인)

- [Supabase: Available regions](https://supabase.com/docs/guides/platform/regions) (Northeast Asia, Seoul `ap-northeast-2`)
- [Supabase: Login with Kakao](https://supabase.com/docs/guides/auth/social-login/auth-kakao)
- [Expo SDK 58 changelog](https://expo.dev/changelog/sdk-58) (React Native 0.88)
- [Render: Regions](https://render.com/docs/regions), [Render: Cron jobs](https://render.com/docs/cronjobs), [Render: Pricing](https://render.com/pricing), [Render: Free instances](https://render.com/docs/free) (2026-12-03 확인: Worker·Cron 무료 없음, 무료 웹은 15분 뒤 잠들고 깨는 데 약 1분. 처음 제안의 근거)
- 동아 클라우드 서비스 간단 안내 (Getting Started, 학교 배포 자료, 2026-12-15 확인): 계정 신청, VM 크기, SSH 접속, `apps.dauai.org` 웹 포트 연결
- 푸시·결제·앱 프레임워크 출처는 [b-stack.md](research/b-stack.md), LLM·STT·TTS는 [voice-stack.md](research/voice-stack.md)
