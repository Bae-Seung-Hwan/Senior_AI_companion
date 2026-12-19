/**
 * 서버 주소. 서버 스택(#1, #82)이 정해지기 전에는 B mock(`tools/mocks/`)에 붙습니다.
 * `.env.local`에 EXPO_PUBLIC_… 값을 넣으면 바뀝니다 (README 참고).
 * 실기기에서는 127.0.0.1이 폰 자신이라 mock을 `--host 0.0.0.0`으로 띄우고 컴퓨터 IP를 넣습니다.
 */
const local = (port: number) => `http://127.0.0.1:${port}`;

export const Api = {
  todo: process.env.EXPO_PUBLIC_TODO_URL ?? local(8045),
  report: process.env.EXPO_PUBLIC_REPORT_URL ?? local(8048),
  /**
   * 보호자 알림 (G1·G4·G5). 실제 B 서버(`server-b`, 기본 8100)와 alert mock(8049) 모두 같은 보호자 경로
   * `/guardian/...`를 줌. B에 붙일 때는 EXPO_PUBLIC_ALERT_URL=http://127.0.0.1:8100
   */
  alert: process.env.EXPO_PUBLIC_ALERT_URL ?? local(8049),
  user: process.env.EXPO_PUBLIC_USER_URL ?? local(8042),
  /** 내 관심사 보기·지우기 (#53). mock은 관심사·모임 mock(8057), 실제 B는 8100 */
  interest: process.env.EXPO_PUBLIC_INTEREST_URL ?? local(8057),
  /** 동네 모임 (#55). mock에는 앱용 모임 API가 없어서 기본값도 실제 B 서버(8100) */
  meetup: process.env.EXPO_PUBLIC_MEETUP_URL ?? local(8100),
  /** 토큰 등록은 실제 B에서만 지원합니다. 시연용 mock을 쓸 때는 비워 둡니다. */
  push: process.env.EXPO_PUBLIC_PUSH_URL,
  /** A 대화 API (`python -m companion.api_server`, #21) */
  companion: process.env.EXPO_PUBLIC_COMPANION_URL ?? local(8040),
  /** 로그인(#40) 전까지 쓰는 시연용 사용자. mock의 기본 사용자와 같음 */
  demoSeniorId: process.env.EXPO_PUBLIC_DEMO_SENIOR_ID ?? 'u_123',
  /** 보호자 화면의 시연용 보호자 (u_123의 딸). B 시드·mock과 같음 */
  demoGuardianId: process.env.EXPO_PUBLIC_DEMO_GUARDIAN_ID ?? 'u_789',
  /** 서버가 느릴 때 화면이 멈춘 것처럼 보이지 않게 이 시간 뒤에는 실패로 봄 */
  timeoutMs: 8000,
};
