# 앱 (React Native + Expo)

어르신·보호자가 함께 쓰는 앱입니다. **React Native + Expo**(TypeScript, Expo SDK 58)로 확정했습니다 (#1, 기술 스택 PR #82).
서버가 정해지기 전이라 B mock(`tools/mocks/`)에 붙어서 화면을 그립니다.

## 실행

Node 24 이상이 필요합니다.

```bash
# 1) B mock 띄우기 (터미널 4개, 또는 & 로)
python tools/mocks/todo_mock.py
python tools/mocks/report_mock.py
python tools/mocks/alert_mock.py
python tools/mocks/user_mock.py
python tools/mocks/meetup_mock.py   # 대화 화면을 쓸 때만 (A가 부름)

# 1-1) 대화 화면(#19)을 쓸 때만: A 대화 API. 웹으로 볼 때는 브라우저가 부를 수 있게 출처를 줌
cd server && python -m companion.api_server --cors-origin http://localhost:8081 && cd ..

# 2) 앱
cd app
npm install
npm run web        # 브라우저에서 바로 보기 (가장 쉬움)
npm start          # QR 코드 → 폰의 Expo Go, 또는 i / a 로 시뮬레이터
```

mock은 데이터가 비어 있게 시작합니다. 화면에 뭔가 보이게 하려면 `tools/mocks/README.md`의 `curl` 예시로 할 일·요약·알림을 하나씩 넣어 주세요 (사용자는 `u_123`).

**폰에서 볼 때**: 폰에서 `127.0.0.1`은 폰 자신입니다. mock을 `--host 0.0.0.0`으로 띄우고, `app/.env.local`에 컴퓨터 IP를 넣습니다.

```bash
EXPO_PUBLIC_TODO_URL=http://192.168.0.10:8045
EXPO_PUBLIC_REPORT_URL=http://192.168.0.10:8048
EXPO_PUBLIC_ALERT_URL=http://192.168.0.10:8049
EXPO_PUBLIC_USER_URL=http://192.168.0.10:8042
EXPO_PUBLIC_COMPANION_URL=http://192.168.0.10:8040   # A 대화 API (A는 --host 0.0.0.0)
```

**실제 B 서버에 붙일 때** (`server-b/README.md` "로컬에서 띄우기", 기본 8100): 할 일(T1~T4), 보호자 알림(G1 배너·G5), 하루 요약(G1·G3), 어르신 호칭·번호(G1)는 B에 있습니다. 실제 발송기로 예약을 처리하면 푸시 결과와 관계없이 보호자 앱에서 요약을 볼 수 있습니다. 개발용 로그 발송기(`B_NOTIFIER=log`)는 요약 예약을 보존하므로, 로그 모드에서 화면만 시연할 때는 테스트 DB의 발송 줄의 `status`를 `sent`로 바꾸고, `report_shared_sections`에는 공개 시점에 동의한 칸을 저장합니다. 예를 들어 일정만 동의했다면 `ARRAY['schedule']::text[]`, 동의한 칸이 없다면 `ARRAY[]::text[]`를 사용합니다.

```bash
EXPO_PUBLIC_TODO_URL=http://127.0.0.1:8100
EXPO_PUBLIC_ALERT_URL=http://127.0.0.1:8100
EXPO_PUBLIC_REPORT_URL=http://127.0.0.1:8100
EXPO_PUBLIC_USER_URL=http://127.0.0.1:8100
```

보호자 화면은 시연 보호자 `u_789`(`EXPO_PUBLIC_DEMO_GUARDIAN_ID`)로 어르신 `u_123`의 알림을 봅니다 (B 시드·mock과 같음). 웹 앱을 8081이 아닌 포트로 띄우면 B의 `CORS_ORIGINS`에 그 주소를 넣어야 브라우저가 막지 않습니다.

**푸시 알림·결제·음성 인식**은 Expo Go에서 제대로 안 됩니다. 그 기능을 붙일 때는 development build(`npx eas-cli@latest build --profile development`)로 시험합니다.
대화 화면의 음성 인식(`expo-speech-recognition`)은 Expo Go에 없어서 **폰에서는 development build에서만** 됩니다. 웹은 브라우저 음성 인식(Chrome)을 씁니다.

## 보호자 푸시 시험 (#50)

1. [Expo 푸시 설정](https://docs.expo.dev/push-notifications/push-notifications-setup/)에 따라 개발 빌드를 Expo 프로젝트에 연결하고 Android FCM v1 또는 iOS APNs 자격 증명을 설정합니다. Android 빌드에서 `GOOGLE_SERVICES_JSON`에 `google-services.json` 파일 경로를 지정합니다. Expo 프로젝트 ID를 빌드 설정에서 읽지 못할 때는 `.env.local`에 `EXPO_PUBLIC_EAS_PROJECT_ID`를 넣습니다.
2. [B 서버](../server-b/README.md)에 마이그레이션 `004`를 적용하고 `CONNECT_ENV=dev`, `B_NOTIFIER=expo`로 실행합니다. `.env.local`의 `EXPO_PUBLIC_PUSH_URL`, `EXPO_PUBLIC_ALERT_URL`, `EXPO_PUBLIC_REPORT_URL`에 휴대폰에서 접근 가능한 B 서버 주소를 넣습니다.
3. 개발 빌드에서 보호자 홈의 **이 휴대폰에서 보호자 알림 받기**를 누르고 알림을 허용합니다. 긴급 알림은 G5, 일간 요약은 G3, 주간 알림은 보호자 홈을 엽니다. 앱이 닫힌 상태와 열린 상태에서 각각 눌러 봅니다.
4. `high` 알림의 긴급 채널과 `medium`·요약의 일반 채널을 확인합니다. 기기의 방해 금지 예외는 OS에서 사용자가 허용한 설정을 따릅니다. 서버의 영수증 기록과 G3·G5의 열람 기록을 확인합니다.

## 검사

```bash
npm run typecheck   # TypeScript
npm run lint        # ESLint (eslint-config-expo)
npm test            # Jest (jest-expo)
```

CI의 `app` 검사가 PR마다 같은 세 가지를 돌립니다 (`app/`이 바뀔 때만).

## 폴더

| 위치 | 하는 일 |
| --- | --- |
| `src/app/` | 화면. **파일 하나 = 화면 하나** (Expo Router). `senior/`는 어르신, `guardian/`은 보호자 |
| `src/components/` | 큰 글씨·큰 버튼 공통 부품 (#5): `Txt`, `BigButton`, `Card`, `Screen`, `LoadState` |
| `src/constants/theme.ts` | 글자 크기(본문 22pt 이상), 버튼 높이(64 이상), 색. **화면마다 따로 정하지 않고 여기 값만 씀** |
| `src/api/` | 서버 호출. 할 일은 mock의 어르신 앱용 API(`/senior/todos`), 나머지는 mock의 확인용 GET. 실제 B 앱 API가 생기면 `b.ts`만 바꿈 |
| `src/lib/speech.ts` | 시각·날짜 말: "오후 3시 반", "아침 (오전 8시)", "내일". **A `speech.py`와 같은 규칙** (#77 "시각 읽는 법") |
| `src/api/companion.ts` | A 대화 API `POST /conversation/turns` (#21). 한 마디 20초까지 기다림 (A가 Claude·B를 차례로 부름) |
| `src/voice/` | 기기 음성 인식(`expo-speech-recognition`)과 음성 합성(`expo-speech`). **화면은 이 폴더만 부르고** 테스트는 이 폴더를 통째로 바꿈 |
| `src/notifications/channels.ts` | Android 알림 채널 `urgent`(긴급)·`normal`(일반). B가 Expo Push로 보낼 때 `channelId`에 이 값 |

## 지금 있는 화면 (뼈대)

| 화면 | 구성안 | 지금 | 다음 |
| --- | --- | --- | --- |
| 첫 화면 (어르신/보호자 고르기) | — | 시연용 임시 | 로그인(#40) 뒤 없앰 |
| T1 오늘 할 일 | #77 | 오늘 회차 목록 (시각 순, "시간 안 정한 일" 묶음), 끝냄 버튼 (먹었어요·다녀왔어요·했어요) | 읽어 주기, 내일 보기, T2 상세·되돌리기 |
| 말벗 대화 (#19·#20) | — | 말하기 → 기기 STT → A → 답을 글자로 보이고 천천히(0.85배) 읽음. 다시 듣기, 못 들음·못 보냄 안내, 다시 보내기(같은 `message_id`), A가 준 전화(119·109는 다 읽은 뒤 전화 앱, 보호자는 번호가 없어 안내만) | 실기기 확인, 보호자 번호(B 명세 7), `tts_speed` 설정 반영 |
| G1 보호자 홈 | #76 | 진행 중 긴급 알림 배너, 하루 요약 목록 | G3 요약 상세, G5 알림 상세, 어르신께 전화 |

A의 위험 경고 화면(#27), 요약 화면(#30), 홈 추천 카드(#34)는 `src/app/` 아래에 A가 만듭니다.

## 지킬 것

- 글자는 `Txt`, 버튼은 `BigButton`만 씁니다 (큰 글씨·큰 버튼, 화면 읽기 도구 설명 포함)
- 시각을 "15:30"처럼 숫자로 쓰지 않습니다. `src/lib/speech.ts`를 거칩니다
- 서버가 준 시각은 기기 시간대로 바꾸지 않습니다 (B가 어르신 시간대로 줌)
- 로그에 대화 원문·건강 정보를 남기지 않습니다
- Expo API는 버전마다 바뀝니다. 코드를 쓰기 전에 [SDK 58 문서](https://docs.expo.dev/versions/v58.0.0/)를 확인하고, 패키지는 `npx expo install <이름>`으로 넣습니다 ([AGENTS.md](AGENTS.md))
