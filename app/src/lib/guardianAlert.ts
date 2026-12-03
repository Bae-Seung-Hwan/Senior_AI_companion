/**
 * 보호자 긴급 알림 화면(G1 배너, G5 상세)의 문구와 버튼 고르기 (#51, 구성안 `docs/screens/guardian.md` G5).
 * 화면과 떼어 두어 테스트로 규칙을 확인합니다.
 */
import type { AlertType, GuardianAlertDetail } from '@/api/b';
import { dateLabel, timePhrase, wallClock } from '@/lib/speech';

type ForResponse = { type: AlertType; userResponse: string };

/** 모르는 반응 값(명세에 새로 생긴 값 등)일 때. 빈 줄이나 "응급, . 자세히 보기"가 되지 않게 */
export const UNKNOWN_RESPONSE = '어르신 반응을 확인해 주세요';

/** G5 "어르신 반응 문구". 사기의 dismissed는 "괜찮다고"라고 쓰지 않음 (보호자가 안심하면 안 돼서) */
export function responseText(a: ForResponse): string {
  switch (a.userResponse) {
    case 'pending':
      return '아직 대답하지 않으셨어요';
    case 'guardian_check_requested':
      return '가족에게 확인해 보겠다고 하셨어요';
    case 'guardian_call_requested':
      return '보호자 전화를 원하셨어요';
    case 'call_119_requested':
      return '119 연결을 고르셨어요';
    case 'dismissed':
      return a.type === 'fraud' ? '확인은 필요 없다고 하셨어요' : '괜찮다고 하셨어요';
    case 'no_response':
      return '대답이 없으셨어요';
    case 'helpline_requested': // 가칭. #68에서 명세 값이 정해지면 맞춤
      return '109 상담 전화 연결을 고르셨어요';
    default:
      return UNKNOWN_RESPONSE;
  }
}

export function alertTypeLabel(type: AlertType): string {
  return type === 'fraud' ? '사기 의심' : '응급';
}

/**
 * 마음이 힘듦(self_harm)으로 다룰지. category가 없는 응급은 self_harm일 수 있다고 보고 안전한 쪽으로
 * (근거 발화 기본 숨김). 버튼·안내는 category가 self_harm이라고 왔을 때만 109로 바꿈.
 */
function maybeSelfHarm(a: Pick<GuardianAlertDetail, 'type' | 'category'>): boolean {
  return a.type === 'emergency' && (a.category === null || a.category === 'self_harm');
}

const FRAUD_CHECK = '돈을 보내거나 번호를 알려 드리기 전에 어르신께 전화해 사실인지 함께 확인해 주세요.';
const FRAUD_ACTED = '이미 돈을 보내셨다면 은행과 112에 바로 알려 주세요.';

/** 유형별 안내 (한두 문장) */
export function guidance(a: Pick<GuardianAlertDetail, 'type' | 'category' | 'stage'>): string[] {
  if (a.type === 'fraud') {
    if (a.stage === 'already_acted') return [FRAUD_ACTED];
    if (a.stage === null) return [FRAUD_CHECK, FRAUD_ACTED]; // 이미 따르셨는지 모를 때는 둘 다
    return [FRAUD_CHECK];
  }
  if (a.category === 'self_harm') return ['어르신께 먼저 전화해 이야기를 들어 주세요. 109에서도 상담할 수 있어요.'];
  return ['지금 어르신께 전화해 상태를 여쭤봐 주세요. 연락이 닿지 않으면 119에 신고해 주세요.'];
}

export type HelpLine = { label: string; number: '112' | '119' | '109' };

/** 어르신께 전화 다음에 두는 고정 번호 버튼 (어르신 번호와 상관없이 항상 동작) */
export function helpLine(a: Pick<GuardianAlertDetail, 'type' | 'category'>): HelpLine {
  if (a.type === 'fraud') return { label: '112에 전화', number: '112' };
  if (a.category === 'self_harm') return { label: '109에 전화', number: '109' };
  return { label: '119에 전화', number: '119' };
}

/**
 * 근거 발화를 어떻게 보일지.
 * - "none": 칸 자체가 없음 (긴급 알림 동의를 켜지 않았거나 모를 때, 근거 발화가 없을 때)
 * - "collapsed": "어르신이 하신 말 보기"를 한 번 더 눌러야 보임 (self_harm, category 없는 응급)
 * - "shown": 바로 보임
 */
export function evidenceMode(
  a: Pick<GuardianAlertDetail, 'type' | 'category' | 'evidenceText' | 'emergencyAlertConsent'>,
): 'none' | 'collapsed' | 'shown' {
  if (a.emergencyAlertConsent !== true || !a.evidenceText) return 'none';
  return maybeSelfHarm(a) ? 'collapsed' : 'shown';
}

/** "사기 의심 · 오늘 오후 2시 5분". 시각은 어르신 시간대 그대로 (기기 시간대로 바꾸지 않음) */
export function alertHeading(a: Pick<GuardianAlertDetail, 'type' | 'detectedAt'>, today: string): string {
  const clock = a.detectedAt ? wallClock(a.detectedAt) : null;
  const when = clock ? `${dateLabel(clock.date, today)} ${timePhrase(clock.hour, clock.minute)}` : null;
  return [alertTypeLabel(a.type), when].filter(Boolean).join(' · ');
}
