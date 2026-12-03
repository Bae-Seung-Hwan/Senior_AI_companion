import type { GuardianAlert } from '@/api/b';
import { ongoingAlerts } from '@/lib/guardianHome';

const NOW = Date.parse('2026-12-03T14:00:00+09:00');

function alert(over: Partial<GuardianAlert>): GuardianAlert {
  return {
    alertId: 'al_001',
    type: 'emergency',
    severity: 'high',
    userResponse: 'pending',
    receivedAt: '2026-12-03T13:00:00+09:00',
    ...over,
  };
}

const ids = (list: GuardianAlert[]) => list.map((a) => a.alertId);

it('보호자 전화·119를 고른 알림도 보호자가 열기 전까지 보임', () => {
  const list = [
    alert({ alertId: 'call', userResponse: 'guardian_call_requested', openedAt: null }),
    alert({ alertId: '119', userResponse: 'call_119_requested', openedAt: null }),
    alert({ alertId: 'seen', userResponse: 'call_119_requested', openedAt: '2026-12-03T13:05:00+09:00' }),
  ];
  expect(ids(ongoingAlerts(list, NOW))).toEqual(['call', '119']);
});

it('대답하지 않은 것은 열어 봤어도 보임', () => {
  expect(ids(ongoingAlerts([alert({ openedAt: '2026-12-03T13:05:00+09:00' })], NOW))).toEqual(['al_001']);
});

it('24시간이 지난 것은 대답하지 않았어도 안 보임', () => {
  const list = [
    alert({ alertId: 'old', receivedAt: '2026-12-02T13:59:00+09:00' }),
    alert({ alertId: 'edge', receivedAt: '2026-12-02T14:00:01+09:00' }),
  ];
  expect(ids(ongoingAlerts(list, NOW))).toEqual(['edge']);
});

it('열어 봤는지 모르면(서버가 opened_at을 안 줌) dismissed만 뺌', () => {
  const list = [
    alert({ alertId: 'ok', userResponse: 'dismissed' }),
    alert({ alertId: 'call', userResponse: 'guardian_call_requested' }),
    alert({ alertId: 'none', userResponse: 'no_response' }),
  ];
  expect(ids(ongoingAlerts(list, NOW))).toEqual(['call', 'none']);
});

it('최근 것이 먼저', () => {
  const list = [
    alert({ alertId: 'a', receivedAt: '2026-12-03T09:00:00+09:00' }),
    alert({ alertId: 'b', receivedAt: '2026-12-03T03:00:00Z' }), // 12:00 KST
  ];
  expect(ids(ongoingAlerts(list, NOW))).toEqual(['b', 'a']);
});
