import { act, fireEvent, render, screen } from '@testing-library/react-native';

import type { Todo } from '@/api/b';
import SeniorTodos from '@/app/senior/(tabs)/todos';

// 화면이 보일 때 불러오기 → 테스트에서는 처음 그릴 때 한 번
const mockPush = jest.fn();
jest.mock('expo-router', () => ({
  useFocusEffect: (run: () => void) => {
    jest.requireActual('react').useEffect(run, []);
  },
  router: { push: (...a: unknown[]) => mockPush(...a) },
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
  mockPush.mockReset();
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

it('먼저 받은 목록이 늦게 와도 방금 끝낸 표시를 지우지 않음 (#85 A 리뷰 1번)', async () => {
  const loads: ReturnType<typeof deferred<Todo[]>>[] = [];
  mockFetchTodos.mockImplementation(() => {
    const d = deferred<Todo[]>();
    loads.push(d);
    return d.promise;
  });
  mockComplete.mockResolvedValueOnce('2026-12-02T08:05:00+09:00').mockResolvedValueOnce('2026-12-02T10:00:00+09:00');
  await render(<SeniorTodos />);
  await act(async () => loads[0].resolve(list));

  await fireEvent.press(await screen.findByText('먹었어요')); // A 성공 → R1 시작
  await fireEvent.press(screen.getByText('했어요')); // B 성공 → R2 시작
  expect(loads).toHaveLength(3);

  const aDone = todo({ completedAt: '2026-12-02T08:05:00+09:00' });
  const bDone = { ...list[2], completedAt: '2026-12-02T10:00:00+09:00' };
  await act(async () => loads[2].resolve([aDone, list[1], bDone])); // R2 (새 목록)
  await act(async () => loads[1].resolve([aDone, list[1], list[2]])); // R1이 늦게 옴 (B 기록 전 목록)
  expect(screen.getByText('✔ 했어요')).toBeTruthy();
  expect(screen.queryByText('했어요')).toBeNull();
});

it('끝낸 뒤 다시 불러오기가 실패해도 목록과 끝낸 표시를 그대로 둠 (#85 A 리뷰 2번)', async () => {
  mockComplete.mockResolvedValue('2026-12-02T08:05:00+09:00');
  await render(<SeniorTodos />);
  mockFetchTodos.mockRejectedValueOnce(new Error('NETWORK'));
  await fireEvent.press(await screen.findByText('먹었어요'));
  expect(await screen.findByText('✔ 먹었어요 · 오전 8시 5분')).toBeTruthy();
  expect(screen.queryByText(/불러오지 못했어요/)).toBeNull();
  expect(titles()).toEqual(['혈압약', '치과 예약', '관리비 내기']);
});

it('실패 안내는 다시 받은 목록에 끝난 것으로 나오면 지움', async () => {
  mockComplete.mockRejectedValueOnce(new Error('NETWORK')).mockResolvedValueOnce('2026-12-02T16:40:00+09:00');
  await render(<SeniorTodos />);
  await fireEvent.press(await screen.findByText('먹었어요'));
  expect(await screen.findByText('지금은 적지 못했어요. 다시 눌러 주세요.')).toBeTruthy();

  // 다른 줄을 끝내서 다시 받은 목록에, 실패했던 혈압약이 (늦게라도) 기록돼 있음
  mockFetchTodos.mockResolvedValue([todo({ completedAt: '2026-12-02T08:06:00+09:00' }), ...list.slice(1)]);
  await fireEvent.press(screen.getByText('다녀왔어요'));
  expect(await screen.findByText('✔ 먹었어요 · 오전 8시 6분')).toBeTruthy();
  expect(screen.queryByText('지금은 적지 못했어요. 다시 눌러 주세요.')).toBeNull();
});

it('할 일을 누르면 T2 상세, 시간 안 정한 일만 "시간 정하기 >" (T3 몇 시 단계)', async () => {
  await render(<SeniorTodos />);
  await fireEvent.press(await screen.findByLabelText('오후 3시 반, 치과 예약'));
  expect(mockPush).toHaveBeenLastCalledWith({ pathname: '/senior/todos/[id]', params: { id: 't_002' } });
  expect(screen.getAllByLabelText('시간 정하기')).toHaveLength(1);
  await fireEvent.press(screen.getByLabelText('시간 정하기'));
  expect(mockPush).toHaveBeenLastCalledWith({ pathname: '/senior/todos/[id]/edit', params: { id: 't_003', step: 'time' } });
});

it('손으로 추가하기 > (할 일이 없는 날에도)', async () => {
  mockFetchTodos.mockResolvedValue([]);
  await render(<SeniorTodos />);
  expect(await screen.findByText('오늘은 정해 둔 일이 없어요')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('손으로 추가하기'));
  expect(mockPush).toHaveBeenLastCalledWith('/senior/todos/new');
});
