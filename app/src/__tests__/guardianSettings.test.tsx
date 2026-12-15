import { act, fireEvent, render, screen } from '@testing-library/react-native';

import GuardianSettings from '@/app/guardian/settings';

jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    useFocusEffect: (run: () => void | (() => void)) => {
      mockFocus.run = run;
      React.useEffect(run, [run]);
    },
    router: { back: () => mockBack() },
  };
});

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockFocus: { run?: () => void | (() => void) } = {};
const mockBack = jest.fn();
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

it('저장에 실패한 뒤 화면에 돌아오면 서버 값으로 돌아가고, 저장했으면 입력과 안내가 남음', async () => {
  // #123 재리뷰: 폼이 처음 값에 고정돼 저장 못 한 값이 저장된 설정처럼 보였음
  await render(<GuardianSettings />);
  await fireEvent.changeText(await screen.findByLabelText('시'), '7');
  mockSave.mockRejectedValueOnce(new Error('down'));
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(await screen.findByText('저장하지 못했어요. 다시 눌러 주세요.')).toBeTruthy();
  await act(async () => void mockFocus.run?.());
  expect(await screen.findByText('오후 9시')).toBeTruthy();
  expect(screen.queryByText('저장하지 못했어요. 다시 눌러 주세요.')).toBeNull();

  await fireEvent.changeText(screen.getByLabelText('시'), '8');
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(await screen.findByText('저장했어요.')).toBeTruthy();
  mockFetch.mockResolvedValue('20:00');
  await act(async () => void mockFocus.run?.());
  expect(screen.getByText('저장했어요.')).toBeTruthy();
  expect(screen.getByText('오후 8시')).toBeTruthy();
});

it('보호자 홈 버튼은 홈을 새로 쌓지 않고 뒤로 감', async () => {
  await render(<GuardianSettings />);
  await screen.findByText('오후 9시');
  await fireEvent.press(screen.getByLabelText('보호자 홈'));
  expect(mockBack).toHaveBeenCalled();
});
