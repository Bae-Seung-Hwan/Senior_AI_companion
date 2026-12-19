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
npm start          # = expo start --go. QR 코드 → 폰의 Expo Go, 또는 i / a 로 시뮬레이터
npm run dev        # = expo start --dev-client. development build를 설치한 폰·에뮬레이터용
```

`npm run android`/`npm run ios`도 Expo Go로 엽니다 (`--go`). Expo Go에는 음성 인식이 없어서 대화 화면의 말하기는 아래 development build에서 봅니다.

`expo-dev-client`가 들어 있어서 `--go` 없이 `npx expo start`를 하면 Expo Go가 아니라 development build를 엽니다. Expo Go로 볼 때는 `npm start`(또는 `npx expo start --go`)를 씁니다. `npx expo prebuild`/`run:android`를 돌려도 `package.json` 스크립트는 그대로입니다 (`--go`가 붙어 있으면 Expo CLI가 바꾸지 않음). 기기에 빌드해 설치할 때는 `npx expo run:android`를 직접 씁니다.

mock은 데이터가 비어 있게 시작합니다. 화면에 뭔가 보이게 하려면 `tools/mocks/README.md`의 `curl` 예시로 할 일·요약·알림을 하나씩 넣어 주세요 (사용자는 `u_123`).

**폰에서 볼 때**: 폰에서 `127.0.0.1`은 폰 자신입니다. mock을 `--host 0.0.0.0`으로 띄우고, `app/.env.local`에 컴퓨터 IP를 넣습니다.

```bash
EXPO_PUBLIC_TODO_URL=http://192.168.0.10:8045
EXPO_PUBLIC_REPORT_URL=http://192.168.0.10:8048
EXPO_PUBLIC_ALERT_URL=http://192.168.0.10:8049
EXPO_PUBLIC_USER_URL=http://192.168.0.10:8042
EXPO_PUBLIC_INTEREST_URL=http://192.168.0.10:8057   # 내 관심사 (관심사·모임 mock)
EXPO_PUBLIC_MEETUP_URL=http://192.168.0.10:8100   # 동네 모임 (mock에 없음, 실제 B 서버)
EXPO_PUBLIC_COMPANION_URL=http://192.168.0.10:8040   # A 대화 API (A는 --host 0.0.0.0)
```

**실제 B 서버에 붙일 때** (`server-b/README.md` "로컬에서 띄우기", 기본 8100): 할 일(T1~T4), 보호자 알림(G1 배너·G5), 하루 요약(G1·G3), 어르신 호칭·번호(G1)는 B에 있습니다. 실제 발송기로 예약을 처리하면 푸시 결과와 관계없이 보호자 앱에서 요약을 볼 수 있습니다. 개발용 로그 발송기(`B_NOTIFIER=log`)는 요약 예약을 보존하므로, 로그 모드에서 화면만 시연할 때는 테스트 DB의 발송 줄의 `status`를 `sent`로 바꾸고, `report_shared_sections`에는 공개 시점에 동의한 칸을 저장합니다. 예를 들어 일정만 동의했다면 `ARRAY['schedule']::text[]`, 동의한 칸이 없다면 `ARRAY[]::text[]`를 사용합니다.

```bash
EXPO_PUBLIC_TODO_URL=http://127.0.0.1:8100
EXPO_PUBLIC_ALERT_URL=http://127.0.0.1:8100
EXPO_PUBLIC_REPORT_URL=http://127.0.0.1:8100
EXPO_PUBLIC_USER_URL=http://127.0.0.1:8100
EXPO_PUBLIC_INTEREST_URL=http://127.0.0.1:8100
EXPO_PUBLIC_MEETUP_URL=http://127.0.0.1:8100   # 기본값과 같음
```

어르신 하루 요약(R1·R2, #30)도 `EXPO_PUBLIC_REPORT_URL`을 따라갑니다. B(8100)와 report mock(8048) 모두 `/senior/reports`를 줍니다 (#121, #48).

보호자 화면은 시연 보호자 `u_789`(`EXPO_PUBLIC_DEMO_GUARDIAN_ID`)로 어르신 `u_123`의 알림을 봅니다 (B 시드·mock과 같음). 웹 앱을 8081이 아닌 포트로 띄우면 B의 `CORS_ORIGINS`에 그 주소를 넣어야 브라우저가 막지 않습니다.

**푸시 알림·결제·음성 인식**은 Expo Go에서 제대로 안 됩니다. 그 기능을 붙일 때는 development build(`npx eas-cli@latest build --profile development`)로 시험합니다.
대화 화면의 음성 인식(`expo-speech-recognition`)은 Expo Go에 없어서 **폰에서는 development build에서만** 됩니다. 웹은 브라우저 음성 인식(Chrome)을 씁니다.

## 보호자 푸시 시험 (#50)

1. [Expo 푸시 설정](https://docs.expo.dev/push-notifications/push-notifications-setup/)에 따라 개발 빌드를 Expo 프로젝트에 연결하고 Android FCM v1 또는 iOS APNs 자격 증명을 설정합니다. Android 빌드에서 `GOOGLE_SERVICES_JSON`에 `google-services.json` 파일 경로를 지정합니다. Expo 프로젝트 ID를 빌드 설정에서 읽지 못할 때는 `.env.local`에 `EXPO_PUBLIC_EAS_PROJECT_ID`를 넣습니다.
2. [B 서버](../server-b/README.md)에 마이그레이션 `004`를 적용하고 `CONNECT_ENV=dev`, `B_NOTIFIER=expo`로 실행합니다. `.env.local`의 `EXPO_PUBLIC_PUSH_URL`, `EXPO_PUBLIC_ALERT_URL`, `EXPO_PUBLIC_REPORT_URL`에 휴대폰에서 접근 가능한 B 서버 주소를 넣습니다.
3. 개발 빌드에서 보호자 홈의 **이 휴대폰에서 보호자 알림 받기**를 누르고 알림을 허용합니다. 긴급 알림은 G5, 일간 요약은 G3, 주간 알림은 보호자 홈을 엽니다. 앱이 닫힌 상태와 열린 상태에서 각각 눌러 봅니다.
4. `high` 알림의 긴급 채널과 `medium`·요약의 일반 채널을 확인합니다. 기기의 방해 금지 예외는 OS에서 사용자가 허용한 설정을 따릅니다. 서버의 영수증 기록과 G3·G5의 열람 기록을 확인합니다.

## 실기기에서 보기 (development build)

앱 ID는 두 플랫폼 모두 `kr.senioraicompanion.app`입니다 (`app.json`). `android/`·`ios/`는 만들어지는 폴더라 커밋하지 않습니다.

### Android (USB, 이 컴퓨터에서 빌드)

Android SDK(`ANDROID_HOME`)와 JDK 17 이상이 있어야 합니다. 폰은 개발자 옵션에서 **USB 디버깅**을 켜고 연결한 뒤 `adb devices`에 보이는지 확인합니다.

mock·서버를 컴퓨터에 띄운 채로, 폰의 `127.0.0.1:포트`를 컴퓨터로 돌립니다 (IP를 안 바꿔도 됨. 다시 꽂으면 또 해야 함).
실기기와 에뮬레이터가 함께 연결돼 있으면 아래 "기기가 여럿일 때"처럼 기기를 골라야 합니다.

```powershell
# PowerShell
8040,8042,8045,8048,8049,8057,8100 | ForEach-Object { adb reverse "tcp:$_" "tcp:$_" }
```

```bash
# Git Bash·macOS·Linux
for p in 8040 8042 8045 8048 8049 8057 8100; do adb reverse tcp:$p tcp:$p; done
```

```bash
npx expo run:android   # 처음엔 몇 분 걸림. 설치 뒤 Metro에 붙어서 열림
```

**기기가 여럿일 때** (실기기 + 에뮬레이터): `adb reverse`가 `more than one device/emulator`로 실패하고, Expo CLI가 다른 기기에 설치할 수 있습니다. `adb devices`로 일련번호를 보고 같은 기기를 고릅니다.

```powershell
adb devices                                   # 예: R3CN90ABCDE  device / emulator-5554  device
$s = "R3CN90ABCDE"
8040,8042,8045,8048,8049,8057,8100 | ForEach-Object { adb -s $s reverse "tcp:$_" "tcp:$_" }
npx expo run:android --device   # 값 없이: 연결된 기기 목록에서 위 $s와 같은 기기를 고름
```

```bash
s=R3CN90ABCDE
for p in 8040 8042 8045 8048 8049 8057 8100; do adb -s $s reverse tcp:$p tcp:$p; done
npx expo run:android --device   # 값 없이: 연결된 기기 목록에서 위 $s와 같은 기기를 고름
```

**Windows에서 `Filename longer than 260 characters`로 빌드가 깨지면**: SDK 기본 CMake 3.22.1의 ninja가 긴 경로를 못 다뤄서입니다 (reanimated·gesture-handler의 C++ 경로가 깊음). Windows 긴 경로(`LongPathsEnabled=1`)를 켜고, Android Studio SDK Manager → SDK Tools → "Show Package Details"에서 **CMake 3.31.6**(ninja 1.12)을 설치한 뒤 `android/local.properties`에 넣습니다. `subst`로 짧은 드라이브를 만드는 방법은 빌드가 실제 경로로 되돌려서 안 됩니다.

```properties
# 경로에 한글이 있으면 \uXXXX로 적어야 함 (이 파일은 ISO-8859-1로 읽힘)
cmake.dir=C\:/Users/<사용자>/AppData/Local/Android/Sdk/cmake/3.31.6
```

`prebuild`를 다시 돌리면 `android/`가 새로 만들어져 이 줄이 지워질 수 있습니다. 에뮬레이터만 쓸 때는 `android/gradle.properties`의 `reactNativeArchitectures`를 `x86_64`로 바꾸면 훨씬 빠릅니다 (Gradle 속성이라 `expo run:android`의 옵션으로는 안 받음. prebuild를 다시 돌리면 되돌아감).

**에뮬레이터**: Google Play가 들어 있는 이미지(`google_apis_playstore`)여야 음성 인식이 됩니다. 에뮬레이터 확장 설정 → Microphone에서 "Virtual microphone uses host audio input"을 켜면 컴퓨터 마이크로 말할 수 있습니다. C++ 빌드와 에뮬레이터를 같이 돌리면 에뮬레이터가 멈출 수 있으니 빌드가 끝난 뒤 켭니다.

### iPhone (EAS 클라우드 빌드)

Windows에서는 iOS를 빌드할 수 없어서 EAS로 빌드합니다. Expo 계정과 **유료 Apple 개발자 계정**이 있어야 폰에 설치할 수 있습니다.

```bash
npx eas-cli@latest login
npx eas-cli@latest init                   # 처음 한 번: EAS 프로젝트를 만들고 app.json에 projectId를 넣음 (커밋해서 팀이 같은 프로젝트를 씀)
npx eas-cli@latest device:create          # 폰을 등록 (폰에서 링크를 열어 프로필 설치)
npx eas-cli@latest build --profile development --platform ios
npm run dev                               # = expo start --dev-client. 설치한 앱을 열고 이 서버에 붙임
```

빌드가 끝나면 설치 순서:

1. 빌드가 끝날 때 터미널에 나오는 **설치 링크·QR**(또는 expo.dev의 그 빌드 페이지)을 iPhone 카메라로 열어 앱을 설치합니다. `device:create`로 등록한 폰에만 설치됩니다
2. **iOS 16 이상은 개발자 모드를 켜야 앱이 열립니다**: 설정 → 개인정보 보호 및 보안 → 개발자 모드 → 켬 → 재시동 → 켜겠냐는 창에서 "켬". 메뉴가 안 보이면 설치한 앱을 한 번 눌러 열려고 하면 나타납니다 ([Expo 안내](https://docs.expo.dev/guides/ios-developer-mode/))
3. 컴퓨터에서 `npm run dev`를 띄우고, 폰에서 설치한 앱을 열어 같은 Wi‑Fi의 개발 서버를 고릅니다 (안 보이면 앱의 "Enter URL manually"에 `http://<컴퓨터 IP>:8081`)

iPhone은 `adb reverse`가 없어서 폰의 `127.0.0.1`이 폰 자신입니다. 서버를 모두 LAN에 열고 `app/.env.local`에 컴퓨터 IP를 넣습니다. **A 대화 API를 빼먹으면 말하기 → 답변이 안 됩니다** (A도 기본은 컴퓨터 안에서만 받음).

```bash
# 컴퓨터에서: A 대화 API를 LAN에 염 (mock을 쓰면 mock도 --host 0.0.0.0)
cd server && python -m companion.api_server --host 0.0.0.0
```

```bash
# app/.env.local (192.168.0.10 자리에 컴퓨터 IP). 실제 B 서버(8100)에 붙일 때
EXPO_PUBLIC_TODO_URL=http://192.168.0.10:8100
EXPO_PUBLIC_ALERT_URL=http://192.168.0.10:8100
EXPO_PUBLIC_REPORT_URL=http://192.168.0.10:8100
EXPO_PUBLIC_USER_URL=http://192.168.0.10:8100
EXPO_PUBLIC_INTEREST_URL=http://192.168.0.10:8100
EXPO_PUBLIC_COMPANION_URL=http://192.168.0.10:8040   # A 대화 API
```

mock에 붙일 때는 위 "폰에서 볼 때"의 변수를 씁니다. **`--host 0.0.0.0`은 같은 Wi‑Fi의 누구나 인증 없이 부를 수 있으니** 집처럼 믿을 수 있는 네트워크에서만 쓰고, 끝나면 기본(127.0.0.1)으로 되돌립니다. B도 `uvicorn ... --port 8100 --host 0.0.0.0`처럼 LAN에 띄워야 합니다 (`server-b/README.md` "로컬에서 띄우기"). `.env.local`을 바꾸면 Metro를 다시 띄웁니다.

### 대화 화면 확인할 것 (#19·#20)

첫 화면 → "어르신 · 말벗과 이야기" → 말하기 → 답을 글자로 보고 소리로 듣기까지 한 번에 되는지 봅니다. 그 밖에:

- [ ] 처음 말하기를 누르면 마이크·음성 인식 권한 창이 뜨고, 거절하면 설정 안내가 나옴
- [ ] 말하는 동안 알아들은 글자가 바로 보임, "다 말했어요"로 끝낼 수 있음
- [ ] 말을 2초쯤 멈춰도 끊기지 않음 (**Android**: 쉼 2.5초 요청을 무시하는 기기가 많음)
- [ ] 인식 뒤 답변 소리가 작아지거나 수화기로 나지 않음 (**iOS**)
- [ ] 무음 모드에서도 답변이 들림 (**iOS**)
- [ ] 아무 말 안 하면 "잘 못 들었어요. 다시 말씀해 주세요."
- [ ] 다시 듣기, 읽는 중 화면을 떠나면 소리가 멈춤
- [ ] 사투리 섞인 말이 알아들어짐 (#20 완료 조건)
- [ ] 답변이 평소보다 느린 속도(0.85배)로 읽힘 (#20 완료 조건)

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
| `src/lib/todoCard.ts`, `src/components/TodoConfirmCard.tsx` | 대화 중 말로 등록 확인 카드 (T5). A가 주는 `todo_card`를 크게 보여 주고, 버튼은 `POST /conversation/todo-answer`로 말로 대답한 것과 같이 넘김 |
| `src/voice/` | 기기 음성 인식(`expo-speech-recognition`)과 음성 합성(`expo-speech`). **화면은 이 폴더만 부르고** 테스트는 이 폴더를 통째로 바꿈 |
| `src/notifications/channels.ts` | Android 알림 채널 `urgent`(긴급)·`normal`(일반). B가 Expo Push로 보낼 때 `channelId`에 이 값 |

## 지금 있는 화면 (뼈대)

| 화면 | 구성안 | 지금 | 다음 |
| --- | --- | --- | --- |
| 첫 화면 (어르신/보호자 고르기) | — | 시연용 임시 | 로그인(#40) 뒤 없앰 |
| T1 오늘 할 일 | #77 | 오늘 회차 목록 (시각 순, "시간 안 정한 일" 묶음), 끝냄 버튼 (먹었어요·다녀왔어요·했어요) | 읽어 주기, 내일 보기, T2 상세·되돌리기 |
| 말벗 대화 (#19·#20) | — | 말하기 → 기기 STT → A → 답을 글자로 보이고 천천히(0.85배) 읽음. 다시 듣기, 못 들음·못 보냄 안내, 다시 보내기(같은 `message_id`), A가 준 전화(119·109는 다 읽은 뒤 전화 앱, 보호자는 번호가 없어 안내만), 할 일 확인 카드(T5: 네·아니요, 아침·점심·저녁·주무시기 전·몰라요 버튼) | 실기기 확인, 보호자 번호(B 명세 7), `tts_speed` 설정 반영 |
| G1 보호자 홈 | #76 | 진행 중 긴급 알림 배너, 하루 요약 목록 | G3 요약 상세, G5 알림 상세, 어르신께 전화 |

A의 위험 경고 화면(#27), 요약 화면(#30), 홈 추천 카드(#34)는 `src/app/` 아래에 A가 만듭니다.

## 지킬 것

- 글자는 `Txt`, 버튼은 `BigButton`만 씁니다 (큰 글씨·큰 버튼, 화면 읽기 도구 설명 포함)
- 시각을 "15:30"처럼 숫자로 쓰지 않습니다. `src/lib/speech.ts`를 거칩니다
- 서버가 준 시각은 기기 시간대로 바꾸지 않습니다 (B가 어르신 시간대로 줌)
- 로그에 대화 원문·건강 정보를 남기지 않습니다
- Expo API는 버전마다 바뀝니다. 코드를 쓰기 전에 [SDK 58 문서](https://docs.expo.dev/versions/v58.0.0/)를 확인하고, 패키지는 `npx expo install <이름>`으로 넣습니다 ([AGENTS.md](AGENTS.md))
