import { fireEvent, render, screen } from '@testing-library/react-native';

import GuardianSettings from '@/app/guardian/settings';

jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return { useFocusEffect: (run: () => void | (() => void)) => React.useEffect(run, [run]) };
});

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockFetch = jest.fn<Promise<string | null>, [string]>();
const mockSave = jest.fn<Promise<void>, [string, string | null]>();
jest.mock('@/api/reportPreferences', () => ({
  fetchReportTime: (id: string) => mockFetch(id),
  saveReportTime: (id: string, time: string | null) => mockSave(id, time),
}));

beforeEach(() => {
  mockFetch.mockReset().mockResolvedValue('21:00');
  mockSave.mockReset().mockResolvedValue();
});

it('저장된 시각을 말로 보여 주고 오전과 시·분을 HH:MM으로 저장함', async () => {
  await render(<GuardianSettings />);
  expect(await screen.findByText('오후 9시')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('오전'));
  await fireEvent.changeText(screen.getByLabelText('시'), '8');
  await fireEvent.changeText(screen.getByLabelText('분'), '7');
  expect(screen.getByText('오전 8시 7분')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(await screen.findByText('저장했어요.')).toBeTruthy();
  expect(mockSave).toHaveBeenCalledWith('u_789', '08:07');
});

it('유효하지 않은 시각은 막고 기본 모드를 null로 저장함', async () => {
  await render(<GuardianSettings />);
  await fireEvent.changeText(await screen.findByLabelText('시'), '13');
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(screen.getByText('시는 1부터 12까지, 분은 0부터 59까지 적어 주세요.')).toBeTruthy();
  expect(mockSave).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByLabelText('기본 시간에 받기'));
  expect(screen.queryByLabelText('시')).toBeNull();
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(await screen.findByText('저장했어요.')).toBeTruthy();
  expect(mockSave).toHaveBeenCalledWith('u_789', null);
});
