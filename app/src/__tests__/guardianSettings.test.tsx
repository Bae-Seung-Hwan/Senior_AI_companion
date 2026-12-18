import { act, fireEvent, render, screen } from '@testing-library/react-native';

import GuardianSettings from '@/app/guardian/(tabs)/settings';

jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    useFocusEffect: (run: () => void | (() => void)) => {
      mockFocus.run = run;
      React.useEffect(run, [run]);
    },
    router: { back: () => mockBack(), canGoBack: () => mockCanGoBack(), replace: (path: string) => mockReplace(path) },
  };
});

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockFocus: { run?: () => void | (() => void) } = {};
const mockBack = jest.fn();
const mockCanGoBack = jest.fn();
const mockReplace = jest.fn();
const mockFetch = jest.fn<Promise<string | null>, [string]>();
const mockSave = jest.fn<Promise<void>, [string, string | null]>();
jest.mock('@/api/reportPreferences', () => ({
  fetchReportTime: (id: string) => mockFetch(id),
  saveReportTime: (id: string, time: string | null) => mockSave(id, time),
}));

beforeEach(() => {
  mockFetch.mockReset().mockResolvedValue('21:00');
  mockSave.mockReset().mockImplementation(async (_id, time) => {
    mockFetch.mockResolvedValue(time);
  });
  mockCanGoBack.mockReset().mockReturnValue(true);
  mockReplace.mockClear();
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

it('저장에 실패해도 재조회가 입력을 지우지 않고, 다시 저장하면 성공 안내가 남음', async () => {
  await render(<GuardianSettings />);
  await fireEvent.changeText(await screen.findByLabelText('시'), '7');
  mockSave.mockRejectedValueOnce(new Error('down'));
  await fireEvent.press(screen.getByLabelText('저장하기'));
  expect(await screen.findByText('저장하지 못했어요. 다시 눌러 주세요.')).toBeTruthy();
  await act(async () => void mockFocus.run?.());
  expect(screen.getByText('오후 7시')).toBeTruthy();
  expect(screen.getByText('저장하지 못했어요. 다시 눌러 주세요.')).toBeTruthy();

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

it('뒤로 갈 화면이 없으면 보호자 홈으로 이동함', async () => {
  mockCanGoBack.mockReturnValue(false);
  await render(<GuardianSettings />);
  await screen.findByText('오후 9시');
  await fireEvent.press(screen.getByLabelText('보호자 홈'));
  expect(mockReplace).toHaveBeenCalledWith('/guardian');
});

it('저장 중에 이전 서버 값을 받아도 편집값과 저장 상태가 유지됨', async () => {
  let finish!: () => void;
  mockSave.mockReturnValueOnce(new Promise<void>((resolve) => { finish = resolve; }));
  await render(<GuardianSettings />);
  await fireEvent.changeText(await screen.findByLabelText('시'), '11');
  expect(screen.getByText(/방해 금지 시간과 겹치면/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('저장하기'));
  await act(async () => void mockFocus.run?.());
  expect(screen.getByText('오후 11시')).toBeTruthy();
  expect(screen.getByLabelText('저장 중이에요')).toBeTruthy();
  mockFetch.mockResolvedValue('23:00');
  await act(async () => finish());
  expect(screen.getByText('저장했어요.')).toBeTruthy();
});
