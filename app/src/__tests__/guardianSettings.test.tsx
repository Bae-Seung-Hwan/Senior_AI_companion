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

const timeInput = '요약 받는 시간, 숫자 네 자리';

beforeEach(() => {
  mockFetch.mockReset().mockResolvedValue('21:00');
  mockSave.mockReset().mockResolvedValue();
});

it('저장된 시각을 불러오고 입력한 네 자리를 HH:MM으로 저장함', async () => {
  await render(<GuardianSettings />);
  const input = await screen.findByLabelText(timeInput);
  expect(input.props.value).toBe('2100');
  await fireEvent.changeText(input, '2130');
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(await screen.findByText('저장했어요.')).toBeTruthy();
  expect(mockSave).toHaveBeenCalledWith('u_789', '21:30');
});

it('유효하지 않은 시각은 막고 빈 입력은 기본 시각으로 저장함', async () => {
  await render(<GuardianSettings />);
  const input = await screen.findByLabelText(timeInput);
  await fireEvent.changeText(input, '2400');
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(screen.getByText('00시부터 23시 사이의 시간을 숫자 네 자리로 적어 주세요.')).toBeTruthy();
  expect(mockSave).not.toHaveBeenCalled();
  await fireEvent.changeText(input, '');
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(await screen.findByText('저장했어요.')).toBeTruthy();
  expect(mockSave).toHaveBeenCalledWith('u_789', null);
});
