import { fireEvent } from '@testing-library/react-native';
import { renderRouter, screen } from 'expo-router/testing-library';
import { AppState, Text } from 'react-native';

import * as api from '@/api/b';
import SeniorHome, { greeting, todayTitle } from '@/app/senior/(tabs)/index';
import SeniorTabs from '@/app/senior/(tabs)/_layout';
import SeniorLayout from '@/app/senior/_layout';

jest.mock('@/api/b');
const b = jest.mocked(api);

jest.mock('@/lib/speech', () => ({
  ...jest.requireActual('@/lib/speech'),
  todayIn: () => '2026-12-18',
}));

const todo = (over: Partial<api.Todo>): api.Todo => ({
  todoId: 't_1',
  kind: 'medication',
  title: '저녁 혈압약',
  occurrenceDate: '2026-12-18',
  at: '2026-12-18T18:00:00+09:00',
  timeHint: null,
  repeat: { freq: 'daily', weekdays: null },
  completedAt: null,
  ...over,
});

// 탭 화면은 가벼운 대역으로 (각 화면은 따로 테스트함). 홈만 실제 화면
const stub = (name: string) => {
  const Stub = () => <Text>{name} 화면</Text>;
  Stub.displayName = name;
  return Stub;
};
const routes = {
  'senior/_layout': SeniorLayout,
  'senior/(tabs)/_layout': SeniorTabs,
  'senior/(tabs)/index': SeniorHome,
  'senior/(tabs)/todos': stub('할 일'),
  'senior/(tabs)/reports': stub('하루 요약'),
  'senior/(tabs)/profile': stub('내 정보'),
  'senior/sharing': stub('공유 범위'),
  'senior/talk': stub('말벗 대화'),
  'senior/todos/[id]/index': stub('할 일 상세'),
  'senior/reports/past': stub('지난 요약'),
};

beforeEach(() => {
  jest.resetAllMocks();
  jest.spyOn(AppState, 'addEventListener').mockReturnValue({ remove: jest.fn() });
  b.fetchMyName.mockResolvedValue('김순자 님');
  b.fetchTodos.mockResolvedValue([
    todo({ todoId: 't_walk', kind: 'task', title: '동네 공원 산책', at: '2026-12-18T10:00:00+09:00', repeat: null, completedAt: '2026-12-18T10:05:00+09:00' }),
    todo({}),
    todo({ todoId: 't_dentist', kind: 'appointment', title: '치과', occurrenceDate: '2026-12-19', at: '2026-12-19T15:00:00+09:00', repeat: null }),
  ]);
});

it('어르신 탭 바: 홈 · 할 일 · [말벗 마이크] · 하루 요약 · 내 정보, 지금 탭만 선택됨', async () => {
  const { getPathname } = await renderRouter(routes, { initialUrl: '/senior' });
  await screen.findByText('저녁 혈압약');
  expect(screen.getAllByRole('tab').map((t) => t.props.accessibilityLabel)).toEqual(['홈', '할 일', '하루 요약', '내 정보']);
  expect(screen.getByRole('tab', { name: '홈' }).props.accessibilityState).toEqual({ selected: true });
  expect(screen.getByRole('tab', { name: '할 일' }).props.accessibilityState).toEqual({ selected: false });

  await fireEvent.press(screen.getByRole('tab', { name: '내 정보' }));
  expect(getPathname()).toBe('/senior/profile');
  expect(screen.getByRole('tab', { name: '내 정보' }).props.accessibilityState).toEqual({ selected: true });
});

it('가운데 마이크는 대화 화면을 바로 열고, 대화 화면에는 탭 바가 없음', async () => {
  const { getPathname } = await renderRouter(routes, { initialUrl: '/senior' });
  await screen.findByText('저녁 혈압약');
  await fireEvent.press(screen.getByRole('button', { name: '말벗과 이야기하기' }));
  expect(getPathname()).toBe('/senior/talk');
  expect(await screen.findByText('말벗 대화 화면')).toBeTruthy();
  expect(screen.queryByRole('tab', { name: '홈' })).toBeNull();
});

it('홈: 호칭 인사, 오늘 다음 할 일(시각·반복·끝냄 버튼), 오늘 끝낸 일. 내일 일은 안 나옴', async () => {
  await renderRouter(routes, { initialUrl: '/senior' });
  expect(await screen.findByText(/^김순자 님, /)).toBeTruthy();
  expect(screen.getByText('12월 18일 금요일')).toBeTruthy();
  expect(screen.getByText('오후 6시')).toBeTruthy();
  expect(screen.getByText('매일')).toBeTruthy();
  expect(screen.getByRole('button', { name: '먹었어요' })).toBeTruthy();
  expect(screen.getByText('동네 공원 산책')).toBeTruthy();
  expect(screen.getByText('오전 10시 5분 · 했어요')).toBeTruthy();
  expect(screen.queryByText('치과')).toBeNull();
});

it('홈: 호칭을 못 받아도 "어르신"으로 부르고, 오늘 할 일이 없으면 그렇게 말함', async () => {
  b.fetchMyName.mockRejectedValue(new Error('offline'));
  b.fetchTodos.mockResolvedValue([]);
  await renderRouter(routes, { initialUrl: '/senior' });
  expect(await screen.findByText(/^어르신, /)).toBeTruthy();
  expect(screen.getByText('오늘은 정해 둔 일이 없어요')).toBeTruthy();
  expect(screen.queryByText('오늘 한 일')).toBeNull();
});

it.each([
  ['/senior/todos', '할 일 화면'],
  ['/senior/todos/t_1', '할 일 상세 화면'],
  ['/senior/reports', '하루 요약 화면'],
  ['/senior/reports/past', '지난 요약 화면'],
  ['/senior/profile', '내 정보 화면'],
  ['/senior/sharing', '공유 범위 화면'],
  ['/senior/talk', '말벗 대화 화면'],
])('예전 주소 %s 도 그대로 열림', async (url, text) => {
  const { getPathname } = await renderRouter(routes, { initialUrl: url });
  expect(await screen.findByText(text)).toBeTruthy();
  expect(getPathname()).toBe(url);
});

it('인사말과 날짜 글자', () => {
  expect(greeting('2026-12-18T08:30:00')).toBe('좋은 아침이에요');
  expect(greeting('2026-12-18T12:00:00')).toBe('좋은 오후예요');
  expect(greeting('2026-12-18T19:00:00')).toBe('편안한 저녁이에요');
  expect(todayTitle('2026-12-18')).toBe('12월 18일 금요일');
});
