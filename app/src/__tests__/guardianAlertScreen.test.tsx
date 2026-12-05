import { act, render, screen } from '@testing-library/react-native';

import type { GuardianAlertDetail } from '@/api/b';
import GuardianAlertScreen from '@/app/guardian/alerts/[id]';

// 화면이 보일 때 부르는 함수들. focusAgain()으로 "화면이 다시 보임"을 흉내 냄
const mockFocusRuns = new Set<() => void>();
async function focusAgain() {
  await act(async () => mockFocusRuns.forEach((run) => run()));
}
jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    Stack: { Screen: () => null },
    useLocalSearchParams: () => ({ id: 'al_001' }),
    useFocusEffect: (run: () => void) => {
      React.useEffect(() => {
        mockFocusRuns.add(run);
        run();
        return () => {
          mockFocusRuns.delete(run);
        };
      }, [run]);
    },
  };
});

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockFetchAlert = jest.fn<Promise<GuardianAlertDetail | null>, [string]>();
const mockMarkOpened = jest.fn<Promise<void>, [string]>();
jest.mock('@/api/b', () => ({
  fetchGuardianAlert: (id: string) => mockFetchAlert(id),
  markAlertOpened: (id: string) => mockMarkOpened(id),
}));

jest.mock('@/lib/speech', () => ({
  ...jest.requireActual('@/lib/speech'),
  todayIn: () => '2026-11-27',
}));

const alert: GuardianAlertDetail = {
  alertId: 'al_001',
  type: 'emergency',
  severity: 'high',
  userResponse: 'no_response',
  receivedAt: '2026-11-27T14:05:13+09:00',
  reason: '넘어지셨다고 하심',
  category: 'fall',
  stage: 'acute',
  detectedAt: '2026-11-27T14:05:12+09:00',
  evidenceText: null,
  emergencyAlertConsent: null,
  phone: null,
};

beforeEach(() => {
  mockFocusRuns.clear();
  mockFetchAlert.mockReset().mockResolvedValue(alert);
  mockMarkOpened.mockReset().mockResolvedValue();
});

it('알림이 보이면 열어 본 기록을 남김 (재알림 취소)', async () => {
  await render(<GuardianAlertScreen />);
  expect(await screen.findByText('넘어지셨다고 하심')).toBeTruthy();
  expect(mockFetchAlert).toHaveBeenCalledWith('al_001');
  expect(mockMarkOpened).toHaveBeenCalledTimes(1);
  expect(mockMarkOpened).toHaveBeenCalledWith('al_001');
});

it('화면이 다시 보이면 다시 남김 (#76 "다시 열 때")', async () => {
  await render(<GuardianAlertScreen />);
  await screen.findByText('넘어지셨다고 하심');
  await focusAgain();
  expect(mockMarkOpened).toHaveBeenCalledTimes(2);
});

it('불러오기에 실패하면 남기지 않음 (보호자가 못 본 알림의 재알림을 막지 않게)', async () => {
  mockFetchAlert.mockRejectedValue(new Error('network'));
  await render(<GuardianAlertScreen />);
  expect(await screen.findByText(/다시 불러오기/)).toBeTruthy();
  expect(mockMarkOpened).not.toHaveBeenCalled();
});

it('없는 알림이면 남기지 않음', async () => {
  mockFetchAlert.mockResolvedValue(null);
  await render(<GuardianAlertScreen />);
  expect(await screen.findByText('이 알림을 찾지 못했어요.')).toBeTruthy();
  expect(mockMarkOpened).not.toHaveBeenCalled();
});

it('기록 남기기가 실패해도 화면은 그대로', async () => {
  mockMarkOpened.mockRejectedValue(new Error('network'));
  await render(<GuardianAlertScreen />);
  expect(await screen.findByText('넘어지셨다고 하심')).toBeTruthy();
  await act(async () => {}); // 실패가 처리될 때까지
  expect(screen.getByText('넘어지셨다고 하심')).toBeTruthy();
  expect(screen.queryByText(/다시 불러오기/)).toBeNull();
});
