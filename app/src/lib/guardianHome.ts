/**
 * G1 보호자 홈의 규칙 (#76 `docs/screens/guardian.md` G1).
 */
import type { GuardianAlert } from '@/api/b';

const DAY_MS = 24 * 60 * 60 * 1000;

/**
 * 진행 중 알림 배너에 보일 알림: **지난 24시간 안**의 긴급 알림 중
 * 보호자가 아직 **열어 보지 않았거나** 어르신이 아직 **대답하지 않은**(`pending`) 것. 최근 것이 먼저.
 *
 * - 어르신이 보호자 전화·119를 고른 알림도 보호자가 열어 보기 전까지 보입니다 (가장 빨리 움직여야 하는 경우, #83 A 리뷰 1번)
 * - 서버가 열어 봤는지(`openedAt`)를 아직 알려 주지 않으면(지금 mock, #76 전) **어르신이 괜찮다고 한(`dismissed`) 것만** 뺍니다
 */
export function ongoingAlerts(alerts: GuardianAlert[], now = Date.now()): GuardianAlert[] {
  return alerts
    .filter((a) => {
      const at = Date.parse(a.receivedAt);
      if (!(now - at < DAY_MS)) return false;
      if (a.userResponse === 'pending') return true;
      if (a.openedAt === undefined) return a.userResponse !== 'dismissed';
      return a.openedAt === null;
    })
    .sort((a, b) => Date.parse(b.receivedAt) - Date.parse(a.receivedAt));
}
