import { act, fireEvent, render, screen } from '@testing-library/react-native';

import { fetchSharing, setSharing, type Sharing, type SharingItem } from '@/api/b';
import SeniorSharing, { SAVE_FAILED } from '@/app/senior/sharing';

let mockFocus: () => void | (() => void);

jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    Stack: { Screen: () => null },
    router: { push: jest.fn(), back: jest.fn() },
    useFocusEffect: (run: () => void | (() => void)) => {
      mockFocus = run;
      React.useEffect(run, [run]);
    },
  };
});
jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const OFF: Sharing = { share_schedule: false, share_health: false, share_mood: false, emergency_alert: false };
const mockFetch = jest.fn<Promise<Sharing>, [string]>();
const mockSet = jest.fn<Promise<Sharing>, [string, SharingItem, boolean]>();
jest.mock('@/api/b', () => ({
  ...jest.requireActual('@/api/b'),
  fetchSharing: (u: string) => mockFetch(u),
  setSharing: (u: string, i: SharingItem, on: boolean) => mockSet(u, i, on),
}));

afterEach(() => jest.restoreAllMocks());

beforeEach(() => {
  mockFetch.mockReset().mockResolvedValue(OFF);
  mockSet.mockReset();
});

test('처음엔 모두 꺼짐, 켜면 B에 보내고 바뀐 값을 보여 줌', async () => {
  mockSet.mockResolvedValue({ ...OFF, share_mood: true });
  await render(<SeniorSharing />);
  expect(await screen.findByText('기분: 안 보여 줌')).toBeTruthy();
  expect(screen.getByText('긴급할 때 하신 말씀: 안 보여 줌')).toBeTruthy();
  await fireEvent.press(screen.getAllByRole('button')[2]); // 일정·건강·기분 순서
  expect(await screen.findByText('기분: 보여 줌')).toBeTruthy();
  expect(mockSet).toHaveBeenCalledWith(expect.any(String), 'share_mood', true);
});

test('저장 실패면 값은 그대로, 안내만', async () => {
  mockSet.mockRejectedValue(new Error('x'));
  await render(<SeniorSharing />);
  await screen.findByText('일정: 안 보여 줌');
  await fireEvent.press(screen.getAllByRole('button')[0]);
  expect(await screen.findByText(SAVE_FAILED)).toBeTruthy();
  expect(screen.getByText('일정: 안 보여 줌')).toBeTruthy();
});

test('다시 확인하면 저장한 값 대신 새 서버 값을 보여 줌', async () => {
  mockSet.mockResolvedValue({ ...OFF, share_mood: true });
  await render(<SeniorSharing />);
  await screen.findByText('기분: 안 보여 줌');
  await fireEvent.press(screen.getAllByRole('button')[2]);
  await screen.findByText('기분: 보여 줌');

  mockFetch.mockRejectedValueOnce(new Error('offline'));
  await act(async () => { mockFocus(); });
  expect(screen.queryByText('기분: 보여 줌')).toBeNull();

  await act(async () => { mockFocus(); });
  await screen.findByText('기분: 안 보여 줌');
  await fireEvent.press(screen.getAllByRole('button')[2]);
  expect(mockSet).toHaveBeenLastCalledWith(expect.any(String), 'share_mood', true);
});

test('API는 B 모양을 앱 값으로 바꿈 (모르는 항목은 꺼짐)', async () => {
  const real = jest.requireActual('@/api/b') as { fetchSharing: typeof fetchSharing; setSharing: typeof setSharing };
  const body = { sharing: { share_health: { granted: true, decided_at: 'x' } } };
  const spy = jest.spyOn(globalThis, 'fetch').mockResolvedValue({ ok: true, status: 200, json: async () => body } as Response);
  expect(await real.fetchSharing('u_123')).toEqual({ ...OFF, share_health: true });
  await real.setSharing('u_123', 'emergency_alert', true);
  const [url, init] = spy.mock.calls[1];
  expect(String(url)).toMatch(/\/senior\/sharing$/);
  expect(JSON.parse(String(init?.body))).toEqual({ user_id: 'u_123', sharing: { emergency_alert: true } });
});
