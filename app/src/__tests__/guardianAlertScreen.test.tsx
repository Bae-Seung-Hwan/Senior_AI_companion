import { act, render, screen, waitFor } from '@testing-library/react-native';
import { AppState, type AppStateStatus } from 'react-native';

import type { GuardianAlertDetail } from '@/api/b';
import GuardianAlertScreen from '@/app/guardian/alerts/[id]';

// 화면이 보일 때 부르는 함수와 그 정리 함수. focusAgain()으로 "화면이 잠깐 가려졌다 다시 보임"을 흉내 냄
type FocusRun = () => void | (() => void);
const mockFocusRuns = new Map<FocusRun, void | (() => void)>();
async function focusAgain() {
  await act(async () => {
    mockFocusRuns.forEach((cleanup) => cleanup?.());
    mockFocusRuns.forEach((_, run) => mockFocusRuns.set(run, run()));
  });
}
let mockId = 'al_001';
jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    Stack: { Screen: () => null },
    useLocalSearchParams: () => ({ id: mockId }),
    useFocusEffect: (run: FocusRun) => {
      React.useEffect(() => {
        mockFocusRuns.set(run, run());
        return () => {
          mockFocusRuns.get(run)?.();
          mockFocusRuns.delete(run);
        };
      }, [run]);
    },
  };
});

// 앱이 앞에 있는지(AppState). setAppState()로 "앱이 백그라운드로 감 / 다시 앞으로 옴"을 흉내 냄
// (jest-expo의 AppState 흉내는 currentState가 함수라서 값으로 바꿔 둠)
let mockAppState: AppStateStatus = 'active';
Object.defineProperty(AppState, 'currentState', { get: () => mockAppState, configurable: true });
const appStateListeners = new Set<(next: AppStateStatus) => void>();
async function setAppState(next: AppStateStatus) {
  mockAppState = next;
  await act(async () => appStateListeners.forEach((listener) => listener(next)));
}

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockFetchAlert = jest.fn<Promise<GuardianAlertDetail | null>, [string]>();
const mockMarkOpened = jest.fn<Promise<void>, [string]>();
// 시연 보호자(u_789)로 부르는지도 봄: 다른 보호자면 실패시킴
const asDemoGuardian = <T,>(g: string, run: () => Promise<T>) =>
  g === 'u_789' ? run() : Promise.reject(new Error(`보호자가 다름: ${g}`));
jest.mock('@/api/b', () => ({
  fetchGuardianAlert: (g: string, id: string) => asDemoGuardian(g, () => mockFetchAlert(id)),
  markAlertOpened: (g: string, id: string) => asDemoGuardian(g, () => mockMarkOpened(id)),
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
  mockId = 'al_001';
  mockFocusRuns.clear();
  mockFetchAlert.mockReset().mockResolvedValue(alert);
  mockMarkOpened.mockReset().mockResolvedValue();
  appStateListeners.clear();
  mockAppState = 'active';
  jest.spyOn(AppState, 'addEventListener').mockImplementation((_type, listener) => {
    appStateListeners.add(listener);
    return { remove: () => appStateListeners.delete(listener) };
  });
});

afterEach(() => {
  jest.restoreAllMocks();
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
  expect(mockFetchAlert).toHaveBeenCalledTimes(2);
  await waitFor(() => expect(mockMarkOpened).toHaveBeenCalledTimes(2));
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

it('다시 보일 때 다시 불러오기가 실패하면 남기지 않음 (보이던 내용은 그대로)', async () => {
  await render(<GuardianAlertScreen />);
  await screen.findByText('넘어지셨다고 하심');
  await waitFor(() => expect(mockMarkOpened).toHaveBeenCalledTimes(1));

  mockFetchAlert.mockRejectedValue(new Error('network'));
  await focusAgain();
  await act(async () => {}); // 실패가 처리될 때까지
  expect(mockFetchAlert).toHaveBeenCalledTimes(2);
  expect(mockMarkOpened).toHaveBeenCalledTimes(1);
  expect(screen.getByText('넘어지셨다고 하심')).toBeTruthy();
});

it('앱이 백그라운드일 때 받아 왔으면 남기지 않고, 다시 앞으로 오면 다시 불러와서 남김', async () => {
  mockAppState = 'background';
  await render(<GuardianAlertScreen />);
  expect(await screen.findByText('넘어지셨다고 하심')).toBeTruthy();
  await act(async () => {});
  expect(mockMarkOpened).not.toHaveBeenCalled();

  await setAppState('active'); // 잠금 해제·앱 전환·같은 알림 푸시로 돌아옴
  expect(mockFetchAlert).toHaveBeenCalledTimes(2);
  await waitFor(() => expect(mockMarkOpened).toHaveBeenCalledTimes(1));
  expect(mockMarkOpened).toHaveBeenCalledWith('al_001');
});

it('받아 오는 사이 화면을 떠나면 남기지 않고, 떠난 뒤에는 앱이 앞으로 와도 다시 불러오지 않음', async () => {
  let finish: (value: GuardianAlertDetail) => void = () => {};
  mockFetchAlert.mockReturnValue(new Promise((resolve) => (finish = resolve)));
  const { unmount } = await render(<GuardianAlertScreen />);
  await unmount();
  await act(async () => finish(alert));
  expect(mockMarkOpened).not.toHaveBeenCalled();

  await setAppState('background');
  await setAppState('active');
  expect(mockFetchAlert).toHaveBeenCalledTimes(1);
  expect(mockMarkOpened).not.toHaveBeenCalled();
});

it('예전 알림 요청이 늦게 와도 그 알림은 남기지 않음 (같은 화면이 다른 알림으로 열림, #86 A 재리뷰)', async () => {
  let finishOld: (value: GuardianAlertDetail) => void = () => {};
  mockFetchAlert.mockImplementation((id) =>
    id === 'al_001' ? new Promise((resolve) => (finishOld = resolve)) : Promise.resolve({ ...alert, alertId: 'al_002' }),
  );
  const { rerender } = await render(<GuardianAlertScreen />);
  mockId = 'al_002'; // al_002 푸시로 같은 화면이 새 id로 열림
  await rerender(<GuardianAlertScreen />);
  await waitFor(() => expect(mockMarkOpened).toHaveBeenCalledWith('al_002'));
  await act(async () => finishOld(alert)); // al_001 요청이 이제야 끝남
  expect(mockMarkOpened).toHaveBeenCalledTimes(1);
  expect(mockMarkOpened).not.toHaveBeenCalledWith('al_001');
});

it('iOS에서 잠깐 inactive였다 돌아온 것은 다시 불러오지 않음 (백그라운드에서 올 때만)', async () => {
  await render(<GuardianAlertScreen />);
  await screen.findByText('넘어지셨다고 하심');
  await setAppState('inactive'); // 제어 센터·Face ID 창
  await setAppState('active');
  expect(mockFetchAlert).toHaveBeenCalledTimes(1);
  await setAppState('background');
  await setAppState('active');
  expect(mockFetchAlert).toHaveBeenCalledTimes(2);
});

it('앱 복귀로 다시 불러오는 중에 화면을 떠나면 그 결과는 버림', async () => {
  await render(<GuardianAlertScreen />);
  await screen.findByText('넘어지셨다고 하심');
  await waitFor(() => expect(mockMarkOpened).toHaveBeenCalledTimes(1));
  let finish: (value: GuardianAlertDetail) => void = () => {};
  mockFetchAlert.mockReturnValue(new Promise((resolve) => (finish = resolve)));
  await setAppState('background');
  await setAppState('active');
  await act(async () => mockFocusRuns.forEach((cleanup) => cleanup?.())); // 화면을 떠남
  await act(async () => finish(alert));
  expect(mockMarkOpened).toHaveBeenCalledTimes(1);
});

it('푸시로 꺼진 앱을 켠 직후 AppState가 unknown이어도 남김', async () => {
  mockAppState = 'unknown';
  await render(<GuardianAlertScreen />);
  await screen.findByText('넘어지셨다고 하심');
  await waitFor(() => expect(mockMarkOpened).toHaveBeenCalledWith('al_001'));
});
