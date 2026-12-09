import { render, screen } from '@testing-library/react-native';

import type { GuardianReport } from '@/api/b';
import GuardianReportScreen from '@/app/guardian/reports/[id]';

jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    Stack: { Screen: () => null },
    useLocalSearchParams: () => ({ id: 'r_1' }),
    useFocusEffect: (run: () => void | (() => void)) => React.useEffect(run, [run]),
  };
});

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockFetch = jest.fn<Promise<GuardianReport | null>, [string, string]>();
const mockMarkOpened = jest.fn<Promise<void>, [string, string]>();
jest.mock('@/api/b', () => ({
  fetchGuardianReport: (g: string, id: string) => mockFetch(g, id),
  markReportOpened: (g: string, id: string) => mockMarkOpened(g, id),
}));

const report: GuardianReport = {
  reportId: 'r_1',
  date: '2026-11-22',
  brief: 'AI와 여섯 번 이야기를 나누셨어요.',
  openedAt: null,
  sections: { mood: '손주 이야기를 하시며 즐거워하셨어요.' },
  completedTodos: null,
  moodLevel: 'good',
};

beforeEach(() => {
  mockFetch.mockReset().mockResolvedValue(report);
  mockMarkOpened.mockReset().mockResolvedValue();
});

it('시연 보호자로 받아 오고, 보이면 열어 본 기록을 남김', async () => {
  await render(<GuardianReportScreen />);
  expect(await screen.findByText('AI와 여섯 번 이야기를 나누셨어요.')).toBeTruthy();
  expect(screen.getByText('하루 기분: 좋으셨어요')).toBeTruthy();
  expect(mockFetch).toHaveBeenCalledWith('u_789', 'r_1');
  expect(mockMarkOpened).toHaveBeenCalledWith('u_789', 'r_1');
});

it('없는 요약이면 안내하고 기록하지 않음', async () => {
  mockFetch.mockResolvedValue(null);
  await render(<GuardianReportScreen />);
  expect(await screen.findByText('이 요약을 찾지 못했어요.')).toBeTruthy();
  expect(mockMarkOpened).not.toHaveBeenCalled();
});

it('기록이 실패해도 화면은 그대로', async () => {
  mockMarkOpened.mockRejectedValue(new Error('x'));
  await render(<GuardianReportScreen />);
  expect(await screen.findByText('AI와 여섯 번 이야기를 나누셨어요.')).toBeTruthy();
});
