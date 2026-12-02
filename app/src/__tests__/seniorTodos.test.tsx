import { act, fireEvent, render, screen } from '@testing-library/react-native';

import type { Todo } from '@/api/b';
import SeniorTodos from '@/app/senior/index';

// 화면이 보일 때 불러오기 → 테스트에서는 처음 그릴 때 한 번
jest.mock('expo-router', () => ({
  useFocusEffect: (run: () => void) => {
    jest.requireActual('react').useEffect(run, []);
  },
}));

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockFetchTodos = jest.fn<Promise<Todo[]>, [string]>();
const mockComplete = jest.fn<Promise<string>, unknown[]>();
jest.mock('@/api/b', () => ({
  fetchTodos: (userId: string) => mockFetchTodos(userId),
  completeTodo: (...args: unknown[]) => mockComplete(...args),
}));

jest.mock('@/lib/speech', () => ({
  ...jest.requireActual('@/lib/speech'),
  todayIn: () => '2026-12-02',
}));

function todo(over: Partial<Todo>): Todo {
  return {
    todoId: 't_001',
    kind: 'medication',
    title: '혈압약',
    occurrenceDate: '2026-12-02',
    at: '2026-12-02T08:00:00+09:00',
    timeHint: 'morning',
    repeat: { freq: 'daily', weekdays: null },
    completedAt: null,
    ...over,
  };
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const list = [
  todo({}),
  todo({ todoId: 't_002', kind: 'appointment', title: '치과 예약', at: '2026-12-02T15:30:00+09:00', timeHint: null, repeat: null }),
  todo({ todoId: 't_003', kind: 'task', title: '관리비 내기', at: null, timeHint: null, repeat: null }),
];

beforeEach(() => {
  mockFetchTodos.mockReset().mockResolvedValue(list);
  mockComplete.mockReset();
});

function titles() {
  return screen.getAllByText(/혈압약|치과 예약|관리비 내기/).map((n) => n.props.children);
}

it('종류별 끝냄 버튼', async () => {
  await render(<SeniorTodos />);
  expect(await screen.findByText('먹었어요')).toBeTruthy();
  expect(screen.getByText('다녀왔어요')).toBeTruthy();
  expect(screen.getByText('했어요')).toBeTruthy();
});

it('누르면 기다리지 않고 바로 바뀌고, 자리는 그대로', async () => {
  const pending = deferred<string>();
  mockComplete.mockReturnValue(pending.promise);
  await render(<SeniorTodos />);
  await fireEvent.press(await screen.findByText('먹었어요'));

  // 서버 답이 오기 전에 이미 "✔ 먹었어요"
  expect(screen.queryByText('먹었어요')).toBeNull();
  expect(screen.getByText(/^✔ 먹었어요 · /)).toBeTruthy();
  expect(titles()).toEqual(['혈압약', '치과 예약', '관리비 내기']);

  const [userId, sent, requestId] = mockComplete.mock.calls[0];
  expect(userId).toBe('u_123');
  expect(sent).toMatchObject({ todoId: 't_001', occurrenceDate: '2026-12-02' });
  expect(typeof requestId).toBe('string');

  // 서버 답의 시각으로 맞춤. 다시 불러온 목록에도 끝낸 것으로 나옴
  mockFetchTodos.mockResolvedValue([todo({ completedAt: '2026-12-02T08:05:00+09:00' }), ...list.slice(1)]);
  await act(async () => pending.resolve('2026-12-02T08:05:00+09:00'));
  expect(await screen.findByText('✔ 먹었어요 · 오전 8시 5분')).toBeTruthy();
  expect(mockFetchTodos).toHaveBeenCalledTimes(2);
  expect(titles()).toEqual(['혈압약', '치과 예약', '관리비 내기']);
});

it('실패하면 버튼으로 되돌리고 안내, 다시 누르면 안내가 사라짐', async () => {
  const first = deferred<string>();
  mockComplete.mockReturnValueOnce(first.promise);
  await render(<SeniorTodos />);
  await fireEvent.press(await screen.findByText('다녀왔어요'));
  expect(screen.getByText('✔ 다녀왔어요')).toBeTruthy();

  await act(async () => first.reject(new Error('NETWORK')));
  expect(screen.getByText('다녀왔어요')).toBeTruthy();
  expect(screen.queryByText('✔ 다녀왔어요')).toBeNull();
  expect(screen.getByText('지금은 적지 못했어요. 다시 눌러 주세요.')).toBeTruthy();

  mockComplete.mockResolvedValueOnce('2026-12-02T16:40:00+09:00');
  await fireEvent.press(screen.getByText('다녀왔어요'));
  expect(screen.queryByText('지금은 적지 못했어요. 다시 눌러 주세요.')).toBeNull();
  expect(await screen.findByText('✔ 다녀왔어요')).toBeTruthy();
  // 누를 때마다 새 request_id
  expect(mockComplete.mock.calls[0][2]).not.toBe(mockComplete.mock.calls[1][2]);
});

it('이미 끝낸 회차는 버튼 없이 끝낸 표시', async () => {
  mockFetchTodos.mockResolvedValue([todo({ completedAt: '2026-12-02T08:05:00+09:00' })]);
  await render(<SeniorTodos />);
  expect(await screen.findByText('✔ 먹었어요 · 오전 8시 5분')).toBeTruthy();
  expect(screen.queryByText('먹었어요')).toBeNull();
});

it('오늘 회차가 아니면 끝냄 버튼이 없음', async () => {
  mockFetchTodos.mockResolvedValue([todo({ occurrenceDate: '2026-12-03', at: '2026-12-03T08:00:00+09:00' })]);
  await render(<SeniorTodos />);
  expect(await screen.findByText('혈압약')).toBeTruthy();
  expect(screen.queryByText('먹었어요')).toBeNull();
});

it('시각이 지났는데 안 끝낸 것에도 따로 표시하지 않음', async () => {
  mockFetchTodos.mockResolvedValue([todo({ at: '2026-12-02T06:00:00+09:00', timeHint: null })]);
  await render(<SeniorTodos />);
  expect(await screen.findByText('먹었어요')).toBeTruthy();
  expect(screen.queryByText(/놓침|늦음|지났/)).toBeNull();
});
