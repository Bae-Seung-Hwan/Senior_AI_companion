# B 영역 기술 후보: 푸시 · 알림톡 · 인앱결제 · DB (#1)

> 상태: **앱 프레임워크는 확정** (React Native + Expo, 2026-12-02). 나머지는 [기술 스택](../tech-stack.md)에 B 제안으로 정리했고 하나씩 정합니다. [voice-stack.md](voice-stack.md)와 같은 방식으로 정리했습니다.
> 가격과 기간은 2026-11-23에 검색한 2차 자료 기준입니다. 계약 전에 각 회사 공식 페이지에서 다시 확인하세요.

> **2026-11-24 A·B 합의: MVP 보호자 전송은 앱 푸시만 합니다.** 알림톡은 MVP 이후로 미룹니다 (A가 기획서 수정 예정). 아래 3장 알림톡 내용은 나중에 붙일 때 참고용으로 남겨 둡니다.

## 0. 먼저 정해야 하는 것: 앱 프레임워크

푸시와 인앱결제는 **앱을 무엇으로 만드는지에 따라** 선택지가 달라집니다. 그래서 회의에서는 앱 프레임워크(React Native+Expo / Flutter / 네이티브)를 먼저 정하고, 아래 표에서 고르는 순서를 권합니다.

**잠정 추천 (B, 2026-11-25)**: **React Native + Expo**. 단, 팀에 Flutter(Dart) 경험자가 있으면 Flutter도 괜찮습니다. 네이티브(Swift + Kotlin)는 2인 팀이 앱을 두 번 만드는 셈이라 제외합니다.

| 우리 조건 | React Native + Expo | Flutter |
| --- | --- | --- |
| **Windows에서 iOS 빌드** (시연·베타) | EAS Build가 Expo의 macOS 클라우드에서 iOS 빌드. Windows·Linux에서도 iOS 빌드 가능 (기기 설치용은 유료 Apple Developer 계정 필요) | iOS 빌드·배포에는 macOS의 Xcode가 필요 → Mac 또는 외부 CI 서비스 |
| **긴급 / 일반 푸시 구분** (명세 4 `high`/`medium`) | `expo-notifications`로 Android 채널 생성, Expo Push가 `channelId`·`interruptionLevel` 지원 (2장 표) | FCM으로 같은 구분 가능 (2장 표) |
| **서버에서 푸시 보내기** | Expo Push: HTTP 요청 한 번 | FCM HTTP v1: 서비스 계정 인증 필요 |
| **인앱결제 검증** (4장 RevenueCat) | 공식 SDK `react-native-purchases`. Expo에서는 development build에서 실제 결제, Expo Go는 미리보기용 mock만 | 공식 SDK `purchases_flutter` |
| **스토어 심사 없이 고치기** | EAS Update로 JS·스타일·이미지 변경을 바로 배포 (네이티브 코드 변경은 새 빌드). 어르신 베타 중 문구·버튼을 자주 고칠 때 유리 | 공식 기능 없음 (외부 서비스) |
| **카카오 SDK** (MVP 이후 카톡 연동) | 카카오 공식 SDK 없음 (JS·Android·iOS·Flutter만 공식). MVP 초대는 OS 공유 창으로 링크를 보내면 충분 | 카카오 공식 Flutter SDK (`kakao_flutter_sdk`, 공유·톡 등 포함) |
| 기기 내장 STT·TTS (voice-stack.md MVP 기준선) | 양쪽 다 라이브러리가 있고 말하기 속도 조절 가능 → 결정에 영향 없음 | 〃 |

- **가장 큰 차이는 첫 줄**: 팀 환경은 A Windows, B Mac·Windows. Flutter면 iOS 빌드·시험을 **B의 Mac 한 대에서만** 할 수 있어 B에게 몰리고, A는 자기 화면을 iPhone에서 직접 확인하기 어렵습니다. Expo면 A도 Windows에서 EAS Build로 iOS 빌드를 만들 수 있습니다. B의 Mac은 iOS 시뮬레이터 확인과 빌드 문제를 풀 때 씁니다
- **정하는 순서**: ① 두 사람의 TypeScript / Dart 경험 확인 → 한쪽이 확실하면 그쪽 (Flutter라면 iOS 빌드 담당을 B로 정해 둠) ② 둘 다 없으면 Expo → 푸시는 Expo Push, 결제는 RevenueCat이 따라 정해짐
- **어느 쪽이든 첫 주에 확인할 위험**: 앱이 꺼져 있을 때 정해진 시각에 복약 알림이 정확히 울리고 소리가 나는지(Android 정확한 알람 권한, iOS 제약), 긴급 채널 푸시가 방해 금지 중에도 오는지. 프레임워크와 상관없는 플랫폼 제약이라 development build로 먼저 시험
- 푸시·결제는 Expo Go가 아니라 **development build**로 개발·시험합니다 (Expo 푸시 설정 안내와 RevenueCat Expo 안내가 development build 기준)

## 1. 우리 서비스에서 중요한 기준

| 기준 | 왜 중요한가 |
| --- | --- |
| 긴급 알림이 빨리, 확실히 도착 | 사기·응급 알림(명세 4)은 몇 초 안에 보호자에게 가야 함 |
| 보호자가 앱을 안 깔아도 받음 **(MVP 이후, 알림톡)** | 자녀가 앱을 설치하기 전에도 카톡으로 요약·긴급 알림을 받아야 이탈이 적음. MVP는 앱 푸시만이라 지킬 수 없음 → 6장 안건 "앱 설치를 어떻게 이끌지"에서 다룸 |
| 민감정보를 외부로 덜 보냄 | 알림톡 본문은 카카오·대행사를 거침 → 건강·대화 내용은 넣지 않음 (#37 리뷰) |
| 시연 일정 | 알림톡은 채널 개설·템플릿 검수에 영업일이 걸림 → 미리 신청해야 함 |
| 2인 팀이 운영 가능 | 직접 만들 것과 맡길 것을 나눔 |

## 2. 앱 푸시

| 후보 | 비용 | 특징 | 비고 |
| --- | --- | --- | --- |
| **FCM** (Firebase Cloud Messaging) | 무료 | Android·iOS 모두 보냄 (iOS는 APNs 경유) | 프레임워크와 상관없이 쓸 수 있는 기본값 |
| **Expo Push** | 무료 (프로젝트당 초당 600건 제한) | Expo 앱이면 설정이 가장 쉬움. 내부적으로 FCM·APNs 사용 | Expo를 고를 때만 |
| APNs 직접 | 무료 (Apple 개발자 연 $99는 어차피 필요) | iOS 전용 | 따로 쓸 이유 적음 |
| OneSignal 등 유료 서비스 | 일정 규모 이상 유료 | 세그먼트·예약·통계 | MVP에는 과함 |

- 세 무료 서비스 모두 **페이로드가 약 4KB로 제한**됩니다. 알림에는 짧은 문장과 ID만 넣고, 내용은 앱에서 서버로 다시 조회합니다
- 예약 발송(복약 알림 #47)은 푸시 서비스가 해주지 않습니다. **서버의 예약 작업이나 기기 로컬 알림**으로 해야 하므로, 서버 스택을 고를 때 예약 작업(스케줄러) 지원을 같이 봅니다
- **5분 뒤 재알림(`high`)과 방해 금지 시간 미루기(`medium`)도 푸시 서비스가 해 주지 않습니다** (명세 #37). 서버가 "보호자가 열어 봄" 기록을 보고 5분 뒤 다시 보내고, 방해 금지 시간에 생긴 `medium`은 아침 시각에 보내도록 예약해야 합니다. 그래서 **서버 스케줄러가 꼭 필요**하고, 서버 스택을 고를 때 같이 봅니다

### `high` / `medium` 구분 지원 (명세 #37)

명세 #37에서 `high`는 긴급 채널 푸시(소리 + 화면 켜짐, 방해 금지 무시), `medium`은 일반 푸시로 나눴습니다. 후보별로 이게 되는지 공식 문서에서 확인한 결과입니다 (2026-11-25).

| 항목 | 플랫폼 (Android / iOS) | FCM (HTTP v1) | Expo Push |
| --- | --- | --- | --- |
| Android 알림 채널 | 앱이 채널을 만들 때 중요도를 정함. `IMPORTANCE_HIGH`는 소리 + 헤드업 표시. **만든 뒤에는 앱이 중요도를 못 바꾸고** 사용자만 바꿀 수 있음 | `android.notification.channel_id` 지원. 앱이 그 채널을 먼저 만들어 둬야 함 (없으면 매니페스트에 지정한 기본 채널로 감) | `channelId` 지원. **기기에 그 채널이 없으면 알림이 표시되지 않음**. 채널은 `expo-notifications`의 `setNotificationChannelAsync`(중요도 `HIGH`/`MAX` 등)로 만듦 |
| Android 방해 금지 무시 | `NotificationChannel.setBypassDnd`: 앱이 방해 금지 정책 접근 권한이 있고, 사용자가 채널 설정을 바꾸기 전일 때만 앱이 설정 가능. 사실상 **사용자 허용이 필요** | 채널 설정을 따름 (메시지 필드 없음) | 채널 옵션에 `bypassDnd`가 있음. 제약에 대한 설명은 Expo 문서에 없음 |
| iOS time-sensitive | 페이로드 `aps`의 `interruption-level`에 `time-sensitive` (값: `passive`/`active`/`time-sensitive`/`critical`). 앱에 Time Sensitive Notifications capability(entitlement)도 켜야 함 — **Apple entitlement 문서 페이지는 이번에 열리지 않아 공식 확인 못 함** | `apns.payload`에 `aps` 사전을 그대로 넣는 방식이라 `interruption-level`도 넣을 수 있을 것으로 보임. **FCM 문서에 `interruption-level`을 직접 언급한 곳은 확인 못 함** | `interruptionLevel` 필드 지원 (`active`/`critical`/`passive`/`time-sensitive`). entitlement 설정 방법은 Expo 푸시 문서에 없음 → app config의 `ios.entitlements`로 직접 넣어야 할 것으로 보임 (확인 못 함) |
| 잠든 기기에 바로 도착 | | `android.priority` `HIGH`. APNs `apns-priority`는 지정 안 하면 10 | `priority` `high`. Android 기본값은 `normal`이라 잠든 기기에서 늦을 수 있음 → `high` 알림은 꼭 `high`로 |

- **정리**: FCM·Expo Push 모두 채널 ID와 iOS interruption level을 지정할 수 있어서, 이 기준으로는 둘 중 무엇을 골라도 됩니다
- 대신 앱이 할 일이 생깁니다: 앱을 처음 켤 때 **채널 두 개(긴급 / 일반)를 만들고**, iOS는 time-sensitive capability를 켭니다. Android 채널 중요도는 나중에 못 바꾸므로 채널 ID와 중요도를 처음에 정해 둡니다
- 방해 금지를 완전히 무시하는 것은 두 플랫폼 모두 사용자 허용(Android 방해 금지 접근) 또는 별도 권한(iOS `critical`은 별도 entitlement 필요)이 걸립니다. 첫 실행 때 보호자에게 허용을 안내하는 화면이 필요한지 앱 설계 때 정합니다

**잠정 추천**: Expo를 쓰면 Expo Push, 아니면 FCM

## 3. 카카오 알림톡 (MVP 이후)

> MVP에서는 쓰지 않습니다 (2026-11-24 합의). 채널 명의·검수 기간 문제가 MVP 일정에서 빠졌습니다.

알림톡은 카카오에 직접 연동할 수 없고 **공식 딜러사(발송 대행사)**를 거쳐야 합니다.

### 준비 절차와 기간

| 단계 | 기간 (2차 자료) | 메모 |
| --- | --- | --- |
| 카카오톡 비즈니스 채널 개설·심사 | 1~3영업일 | 사업자 정보와 **고객센터 연락처**가 필요. 팀 프로젝트라 사업자가 없으면 대행사·학교 쪽 방법 확인 필요 |
| 대행사 가입·채널 연동 | 1일 안팎 | |
| 템플릿 등록·검수 | 2~3영업일 (3~5영업일이라는 자료도 있음) | 검수는 카카오가 하며 대행사가 앞당겨 줄 수 없음. 반려되면 다시 기다려야 함 |

👉 **약 1~2주 여유를 두고 신청해야** 첫 시연에 알림톡을 쓸 수 있습니다. 시연까지 시간이 없으면 **첫 시연은 앱 푸시로만** 하고 알림톡은 뒤에 붙이는 안을 권합니다.

### 대행사 비교

| 대행사 | 건당 단가 (VAT 별도) | 메모 |
| --- | --- | --- |
| 솔라피 | 월 1~9,999건 13원, 1만~10만 건 10원 | 단가표가 공개돼 비교 쉬움, 개발자용 API 문서 |
| NHN Cloud | 요금 계산기로 확인 | 공식 딜러사, 클라우드 다른 서비스와 묶어 쓰기 좋음 |
| 인포뱅크 비즈고 | 5,000건 기준 건당 약 7원 (충전식) | 2026-07 비교 글 기준 |
| 스윗트래커 비즈엠 | 5,000건 기준 건당 약 8원 | 2026-07 비교 글 기준 |

- MVP·베타 규모(월 수천 건)에서는 **어디를 골라도 월 몇만 원 이하**입니다. 가격보다 **API 문서, 테스트 환경, SMS 대체 발송 지원**을 보고 고르는 게 낫습니다
- 알림톡이 실패하면(카톡 미사용 등) **SMS로 대체 발송**하는 기능을 대부분 지원합니다. 긴급 알림(명세 4)에는 켜 두는 것을 권합니다
- **SMS 대체 발송 본문도 알림톡 템플릿과 같은 규칙을 따릅니다.** 문자 본문은 통신사를 거치므로 긴급 알림은 유형과 시각만, 하루 요약은 `brief`와 앱 링크만 넣고 대화 원문·건강·기분 내용은 넣지 않습니다

### 우리 앱에 필요한 템플릿 (미리 검수 신청할 것)

| 템플릿 | 내용 | 관련 이슈 |
| --- | --- | --- |
| 보호자 초대 | "OOO 님이 보호자로 초대했어요" + 수락 링크. **가입 전 보호자의 전화번호가 있어야 보낼 수 있음** (아래 참고) | #40 |
| 하루 요약 | `brief` 한 문장 + 앱에서 자세히 보기 링크 (건강·기분 내용은 넣지 않음) | #48, #50 |
| 주간 요약 (무료 등급) | 주간 한 줄 요약 + 앱 링크 | #52 |
| 긴급 알림 | 유형(사기 의심/응급)과 시각만 + 앱에서 확인 링크 (대화 원문은 넣지 않음) | #49, #50 |

### 보호자 초대는 어떻게 보낼까

알림톡은 받는 사람의 전화번호로 보냅니다. 그런데 초대받는 보호자는 아직 가입 전이라 `users.phone`이 없습니다. 방법은 두 가지입니다.

| 방법 | 필요한 것 | 장점 | 단점 |
| --- | --- | --- | --- |
| **어르신 폰에서 카톡 공유** (초대 링크를 카톡 대화방으로 보냄) | 없음 (카카오 공유 SDK) | 템플릿 검수 없이 바로 쓸 수 있음, 보호자 전화번호를 저장하지 않음 | 어르신이 카톡에서 받을 사람을 직접 골라야 함 |
| 알림톡 "보호자 초대" 템플릿 | 초대할 때 보호자 전화번호를 입력 받아 저장 (#65 `guardian_invites.invitee_phone`) | 어르신은 번호만 말하면 됨 (보호자 원격 설정 #43과도 잘 맞음) | 템플릿 검수 필요, 가입 전 사람의 번호를 잠시 보관 (사용·만료 후 삭제) |

**정함**: MVP는 **카톡 공유**로 합니다 (알림톡을 MVP에서 빼기로 해서). 알림톡 초대는 알림톡을 붙일 때 추가합니다. DB 초안(#65)은 둘 다 되도록 `invitee_phone`을 null 허용으로 두었습니다.

**잠정 추천**: 솔라피 (공개 단가·개발 문서가 명확해서 2인 팀이 바로 쓰기 좋음). NHN Cloud는 서버를 NHN Cloud로 정하면 재검토

## 4. 인앱결제 검증 (#60)

| 후보 | 비용 | 장점 | 단점 |
| --- | --- | --- | --- |
| **직접 구현** (App Store Server API + Google Play Developer API) | 무료 | 외부 의존 없음, 결제 데이터가 우리 서버에만 | 영수증 검증, 갱신·해지·환불 알림(웹훅) 처리를 두 스토어 각각 만들어야 함 |
| **RevenueCat** | 월 추적 매출 $2,500까지 무료, 넘으면 매출의 약 1% (자료마다 차이, 공식 페이지 확인 필요) | 두 스토어를 한 API로, 웹훅·구독 상태 관리 제공, 자녀가 대신 결제하는 흐름에도 유리 | 외부 서비스에 구독 데이터가 감 |

- 베타 기간 매출은 무료 구간 안일 가능성이 높습니다. **MVP는 RevenueCat으로 빨리 붙이고**, 매출이 커지면 직접 구현을 검토하는 안을 권합니다
- 국내 앱이라 **원스토어**나 외부 결제도 나중에 검토 대상입니다 (MVP 제외)

## 5. DB

B 영역 데이터는 서로 **관계가 많고 이력이 중요합니다.**

- 회원 ↔ 보호자 (여러 명), 공유 범위, **동의·철회 이력**(언제 무엇에 동의했는지 지우지 않고 쌓기, #41)
- 할 일·복약 ↔ 알림 예약 ↔ 완료 기록
- 하루 요약 ↔ 보호자별 발송 기록, 긴급 알림 ↔ 발송 기록
- 구독 상태 ↔ 대화 사용량

| 후보 | 맞는 점 | 걸리는 점 |
| --- | --- | --- |
| **PostgreSQL** (관리형: Supabase, AWS RDS, NHN Cloud 등) | 관계·이력 저장에 강함, 트랜잭션으로 중복 방지(`request_id`) 쉬움, 위치 검색(PostGIS)으로 모임 매칭(#54)도 가능 | 서버를 직접 운영하거나 관리형 비용 |
| Firebase Firestore | 앱에서 바로 붙고 FCM과 같은 콘솔 | 관계·이력 조회가 불편, 동의 이력·발송 기록처럼 쌓이는 데이터 비용 예측 어려움 |
| MySQL | 익숙한 팀이면 무난 | PostgreSQL 대비 위치 검색 등 확장 적음 |

**잠정 추천**: PostgreSQL. 2인 팀이면 **관리형(예: Supabase)**으로 운영 부담을 줄이는 안

> 민감정보: 대화·건강 정보를 저장하는 DB는 **국내 리전**과 암호화 지원 여부를 같이 확인합니다.

## 6. 회의 안건 (B 제안)

- [x] ~~알림톡 채널 명의, 이번 주 검수 신청 여부~~ → MVP는 앱 푸시만, 알림톡은 MVP 이후 (2026-11-24)
- [x] ~~보호자 초대 방식~~ → MVP는 카톡 공유 (2026-11-24)
- [x] 앱 프레임워크 먼저 결정 → **React Native + Expo 확정** (2026-12-02, [기술 스택](../tech-stack.md) 1장). 푸시는 Expo Push, 결제는 RevenueCat으로 따라 정함 (제안)
- [ ] 보호자가 앱을 깔기 전에는 요약·긴급 알림을 못 받음 (1장 기준 "앱을 안 깔아도 받음"은 MVP 이후) → 가입·초대 흐름에서 앱 설치를 어떻게 이끌지
- [ ] 인앱결제: RevenueCat으로 시작할지
- [ ] DB: PostgreSQL + 관리형 서비스, 국내 리전

## 7. 결론 (앱만 확정, 나머지는 B 제안)

- 앱 프레임워크: **React Native + Expo (확정, 2026-12-02)**
- 앱 푸시: Expo Push
- 알림톡 대행사: MVP에서는 쓰지 않음 (2026-11-24)
- 인앱결제 검증: RevenueCat
- DB: Supabase PostgreSQL (서울 `ap-northeast-2`), 로그인은 Supabase Auth
- 이유: 2인 팀이 서버를 직접 관리하지 않고 쉽게 쓸 수 있는 것. 자세한 이유는 [기술 스택](../tech-stack.md)

## 출처

- [솔라피 발송 구간별 할인 단가표](https://solapi.com/tiered-pricing)
- [비즈고: 알림톡 업체 비교, 공식 딜러사와 발송 비용 기준](https://blog.bizgo.io/inside/alimtalk-provider-selection-guide/)
- [비즈고: 카카오톡 비즈니스 채널 만들기, 2026년 최신 가이드](https://blog.bizgo.io/howto/create-kakaotalk-business-channel-guide-2026/)
- [비즈고: 알림톡 보내기, 1주일 만에 세팅하는 법](https://blog.bizgo.io/howto/how-to-send-alimtalk/)
- [네이버 클라우드 SENS 비즈메시지 문제 해결](https://guide.ncloud-docs.com/docs/sens-troubleshoot-bizmessage)
- [채널톡 알림톡 도움말](https://docs.channel.io/help/ko/articles/9747de9a)
- [Firebase 요금](https://firebase.google.com/pricing)
- [Courier: Expo vs Firebase FCM](https://www.courier.com/integrations/compare/expo-vs-firebase-fcm)
- [Expo: Send notifications with the Expo Push Service, Message request format](https://docs.expo.dev/push-notifications/sending-notifications/#message-request-format) (`channelId`, `interruptionLevel`, `priority`)
- [Expo: Notifications SDK](https://docs.expo.dev/versions/latest/sdk/notifications/) (`setNotificationChannelAsync`, `AndroidImportance`, `bypassDnd`)
- [Expo: app config `ios.entitlements`](https://docs.expo.dev/versions/latest/config/app/)
- [FCM HTTP v1 projects.messages](https://firebase.google.com/docs/reference/fcm/rest/v1/projects.messages) (`AndroidNotification.channel_id`, `AndroidConfig.priority`, `ApnsConfig.payload`)
- [Apple: Generating a remote notification](https://developer.apple.com/documentation/usernotifications/generating-a-remote-notification) (`aps`의 `interruption-level`)
- [Android: 알림 채널 만들기 및 관리](https://developer.android.com/develop/ui/views/notifications/channels)
- [Android: NotificationChannel.setBypassDnd](https://developer.android.com/reference/android/app/NotificationChannel#setBypassDnd(boolean))
- [RevenueCat 요금](https://revenuecat.com/pricing)
- [Expo: EAS Build](https://docs.expo.dev/build/introduction/) (iOS·Android 클라우드 빌드, macOS 러너)
- [Expo: Development builds](https://docs.expo.dev/develop/development-builds/introduction/) (Windows·Linux에서 iOS 빌드 가능 표)
- [Expo: EAS Update](https://docs.expo.dev/eas-update/introduction/) (스토어 제출 사이 JS·에셋 업데이트)
- [Expo: Push notifications setup](https://docs.expo.dev/push-notifications/push-notifications-setup/)
- [Flutter: Build and release an iOS app](https://docs.flutter.dev/deployment/ios) (Xcode, macOS)
- [RevenueCat: React Native 설치](https://www.revenuecat.com/docs/getting-started/installation/reactnative), [Expo 설치](https://www.revenuecat.com/docs/getting-started/installation/expo), [Flutter 설치](https://www.revenuecat.com/docs/getting-started/installation/flutter)
- [Kakao Developers: Flutter SDK 시작하기](https://developers.kakao.com/docs/ko/flutter/getting-started) (공식 SDK: JavaScript·Android·iOS·Flutter)
