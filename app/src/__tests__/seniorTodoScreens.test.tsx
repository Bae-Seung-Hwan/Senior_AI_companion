import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';

import type { TodoDetail } from '@/api/b';
import { ApiError } from '@/api/http';
import TodoDeleteScreen from '@/app/senior/todos/[id]/delete';
import EditTodoScreen from '@/app/senior/todos/[id]/edit';
import TodoDetailScreen from '@/app/senior/todos/[id]/index';
import NewTodoScreen from '@/app/senior/todos/new';

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn(), dismissTo: jest.fn() };
let mockParams: Record<string, string> = {};
jest.mock('expo-router', () => ({
  useFocusEffect: (run: () => void) => {
    jest.requireActual('react').useEffect(run, []);
  },
  useLocalSearchParams: () => mockParams,
  get router() {
    return mockRouter;
  },
  Stack: { Screen: () => null },
}));

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockApi = {
  fetchTodoDetail: jest.fn(),
  createTodo: jest.fn(),
  updateTodo: jest.fn(),
  deleteTodo: jest.fn(),
  undoTodoDone: jest.fn(),
};
jest.mock('@/api/b', () => ({
  fetchTodoDetail: (...a: unknown[]) => mockApi.fetchTodoDetail(...a),
  createTodo: (...a: unknown[]) => mockApi.createTodo(...a),
  updateTodo: (...a: unknown[]) => mockApi.updateTodo(...a),
  deleteTodo: (...a: unknown[]) => mockApi.deleteTodo(...a),
  undoTodoDone: (...a: unknown[]) => mockApi.undoTodoDone(...a),
}));

jest.mock('@/lib/speech', () => ({
  ...jest.requireActual('@/lib/speech'),
  todayIn: () => '2026-11-28',
}));

function detail(over: Partial<TodoDetail> = {}): TodoDetail {
  return {
    todoId: 't_1',
    kind: 'appointment',
    title: '치과 예약',
    date: '2026-11-29',
    time: '15:30',
    timeHint: null,
    repeat: null,
    sourceType: 'voice',
    clock: '15:30',
    nextAt: '2026-11-29T15:30:00+09:00',
    reminder: true,
    today: null,
    week: null,
    spoken: { originalText: '내일 오후 세 시 반에 치과 예약 있어요', saidOn: '2026-11-27' },
    ...over,
  };
}

const pill = detail({
  todoId: 't_2',
  kind: 'medication',
  title: '혈압약',
  date: '2026-11-20',
  time: null,
  timeHint: 'morning',
  repeat: { freq: 'daily', weekdays: null },
  clock: '08:00',
  nextAt: '2026-11-29T08:00:00+09:00',
  today: { occurrenceDate: '2026-11-28', at: '2026-11-28T08:00:00+09:00', completedAt: '2026-11-28T08:05:00+09:00' },
  week: ['23', '24', '25', '26', '27', '28', '29'].map((d, i) => ({
    date: `2026-11-${d}`,
    occurs: true,
    completed: i !== 2 && i < 6,
  })),
  spoken: null,
});

beforeEach(() => {
  mockParams = { id: 't_1' };
  Object.values(mockRouter).forEach((f) => f.mockReset());
  Object.values(mockApi).forEach((f) => f.mockReset());
});

describe('T2 상세', () => {
  it('한 번짜리: 날짜·시각·알림·근거 발화', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail());
    await render(<TodoDetailScreen />);
    expect(await screen.findByText('치과 예약')).toBeTruthy();
    expect(screen.getByText('11월 29일 일요일 (내일)')).toBeTruthy();
    expect(screen.getByText('오후 3시 반')).toBeTruthy();
    expect(screen.getByText('알림: 내일 오후 3시 반에 소리로 알려 드려요')).toBeTruthy();
    expect(screen.getByText('이렇게 말씀하셨어요')).toBeTruthy();
    expect(screen.getByText('어제 AI와 이야기하실 때')).toBeTruthy();
    expect(mockApi.fetchTodoDetail).toHaveBeenCalledWith('u_123', 't_1');
  });

  it('손으로 추가한 것은 근거 발화 칸이 없음', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail({ sourceType: 'manual', spoken: null }));
    await render(<TodoDetailScreen />);
    await screen.findByText('치과 예약');
    expect(screen.queryByText('이렇게 말씀하셨어요')).toBeNull();
  });

  it('반복: 반복 줄, 오늘 끝냄 + 되돌리기, 이번 주', async () => {
    mockParams = { id: 't_2' };
    mockApi.fetchTodoDetail.mockResolvedValue(pill);
    mockApi.undoTodoDone.mockResolvedValue(undefined);
    await render(<TodoDetailScreen />);
    expect(await screen.findByText('매일 아침 (오전 8시)')).toBeTruthy();
    expect(screen.getByText('오늘은 오전 8시 5분에 드셨어요')).toBeTruthy();
    expect(
      screen.getByLabelText('이번 주, 월요일 했음, 화요일 했음, 수요일 안 함, 목요일 했음, 금요일 했음, 토요일 했음'),
    ).toBeTruthy();

    await fireEvent.press(screen.getByText('아직 안 먹었어요 (되돌리기)'));
    expect(mockApi.undoTodoDone).toHaveBeenCalledWith('u_123', { todoId: 't_2', occurrenceDate: '2026-11-28' });
    expect(mockApi.fetchTodoDetail).toHaveBeenCalledTimes(2); // 되돌린 뒤 다시 받음
  });

  it('되돌리기 실패하면 안내', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(pill);
    mockApi.undoTodoDone.mockRejectedValue(new ApiError(0, 'NETWORK', 'x'));
    await render(<TodoDetailScreen />);
    await fireEvent.press(await screen.findByText('아직 안 먹었어요 (되돌리기)'));
    expect(await screen.findByText('지금은 적지 못했어요. 다시 눌러 주세요.')).toBeTruthy();
  });

  it('시각 미정: 알림 없음 + 시간 정하기 > (T3 몇 시 단계)', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail({ time: null, clock: null, nextAt: null }));
    await render(<TodoDetailScreen />);
    expect(await screen.findByText('시간을 정하지 않아서 알림이 없어요')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('시간 정하기'));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: '/senior/todos/[id]/edit',
      params: { id: 't_1', step: 'time' },
    });
  });

  it('고치기·지우기 버튼', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail());
    await render(<TodoDetailScreen />);
    await fireEvent.press(await screen.findByText('고치기'));
    expect(mockRouter.push).toHaveBeenLastCalledWith({ pathname: '/senior/todos/[id]/edit', params: { id: 't_1' } });
    await fireEvent.press(screen.getByText('지우기'));
    expect(mockRouter.push).toHaveBeenLastCalledWith({ pathname: '/senior/todos/[id]/delete', params: { id: 't_1' } });
  });

  it('없는 할 일', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(null);
    await render(<TodoDetailScreen />);
    expect(await screen.findByText('이 할 일을 찾지 못했어요. 지웠을 수도 있어요.')).toBeTruthy();
  });
});

describe('T4 지우기', () => {
  it('한 번짜리: 묻고, 지우면 소리와 함께 T1로', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail());
    mockApi.deleteTodo.mockResolvedValue(undefined);
    await render(<TodoDeleteScreen />);
    expect(await screen.findByText('치과 예약을 지울까요?')).toBeTruthy();
    expect(screen.getByText('내일 오후 3시 반')).toBeTruthy();
    await fireEvent.press(screen.getByText('네, 지울게요'));
    expect(mockApi.deleteTodo).toHaveBeenCalledWith('u_123', 't_1');
    await waitFor(() => expect(mockRouter.dismissTo).toHaveBeenCalledWith('/senior/todos'));
  });

  it('반복은 "앞으로 다 지울까요?"', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(pill);
    await render(<TodoDeleteScreen />);
    expect(await screen.findByText('앞으로 다 지울까요?')).toBeTruthy();
    expect(screen.getByText('(혈압약, 매일 아침)')).toBeTruthy();
  });

  it('아니요는 지우지 않고 뒤로, 실패하면 안내', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail());
    mockApi.deleteTodo.mockRejectedValue(new ApiError(0, 'NETWORK', 'x'));
    await render(<TodoDeleteScreen />);
    await fireEvent.press(await screen.findByText('아니요, 둘게요'));
    expect(mockRouter.back).toHaveBeenCalled();
    expect(mockApi.deleteTodo).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByText('네, 지울게요'));
    expect(await screen.findByText('지금은 지우지 못했어요. 다시 눌러 주세요.')).toBeTruthy();
    expect(mockRouter.dismissTo).not.toHaveBeenCalled();
  });
});

describe('T3 손으로 추가', () => {
  async function fillUntilConfirm() {
    await render(<NewTodoScreen />);
    expect(screen.getByText('무엇을 하세요?')).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText('할 일 이름'), ' 혈압약 ');
    await fireEvent.press(screen.getByLabelText('약'));
    await fireEvent.press(screen.getByText('다음'));
    expect(screen.getByText('언제 하세요?')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('오늘'));
    expect(screen.getByText('몇 시에 하세요?')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('아침'));
    expect(screen.getByText('되풀이하세요?')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('매일'));
  }

  it('"새로 추가하기"로 오면 이름·종류가 채워져 있음', async () => {
    mockParams = { title: '치과 예약', kind: 'appointment' };
    await render(<NewTodoScreen />);
    expect(screen.getByDisplayValue('치과 예약')).toBeTruthy();
    expect(screen.getByLabelText('일정')).toBeSelected();
    await fireEvent.press(screen.getByText('다음'));
    expect(screen.getByText('언제 하세요?')).toBeTruthy();
  });

  it('한 화면에 하나씩 묻고, 확인 문장 → 등록 → 다 된 화면', async () => {
    mockApi.createTodo.mockResolvedValue({ todoId: 't_9', nextAt: '2026-11-29T08:00:00+09:00', reminder: true });
    await fillUntilConfirm();
    expect(screen.getByText('이렇게 등록할까요?')).toBeTruthy();
    expect(screen.getByText('매일 아침 혈압약')).toBeTruthy();
    expect(screen.getByText('시각: 아침')).toBeTruthy(); // 저장 전에는 알림을 약속하지 않음
    await fireEvent.press(screen.getByText('네'));
    const [userId, fields, requestId] = mockApi.createTodo.mock.calls[0];
    expect(userId).toBe('u_123');
    expect(fields).toEqual({
      kind: 'medication',
      title: '혈압약',
      date: '2026-11-28',
      time: null,
      timeHint: 'morning',
      repeat: { freq: 'daily' },
    });
    expect(typeof requestId).toBe('string');
    expect(await screen.findByText('✔ 등록해 두었어요')).toBeTruthy();
    expect(screen.getByText('알림: 내일 오전 8시에 소리로 알려 드려요')).toBeTruthy();
    await fireEvent.press(screen.getByText('오늘 할 일로'));
    expect(mockRouter.dismissTo).toHaveBeenCalledWith('/senior/todos');
  });

  it('B가 폰으로 알림을 못 보내면(reminder: false) 알려 드린다고 하지 않음', async () => {
    mockApi.createTodo.mockResolvedValue({ todoId: 't_9', nextAt: '2026-11-29T08:00:00+09:00', reminder: false });
    await fillUntilConfirm();
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('✔ 등록해 두었어요')).toBeTruthy();
    expect(screen.getByText('알림은 아직 준비 중이라 소리로 알려 드리지 못해요')).toBeTruthy();
    expect(screen.queryByText(/소리로 알려 드려요/)).toBeNull();
  });

  it('오늘 한 번짜리에 지난 시각이면 몇 시 단계로 (날짜를 다시 골라도 같은 실패라서)', async () => {
    mockApi.createTodo.mockRejectedValue(new ApiError(400, 'INVALID_DATE', 'x'));
    await render(<NewTodoScreen />);
    await fireEvent.changeText(screen.getByLabelText('할 일 이름'), '관리비 내기');
    await fireEvent.press(screen.getByLabelText('할 일'));
    await fireEvent.press(screen.getByText('다음'));
    await fireEvent.press(screen.getByLabelText('오늘'));
    await fireEvent.press(screen.getByLabelText('아침'));
    await fireEvent.press(screen.getByLabelText('한 번만'));
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('이미 지난 날짜나 시각이에요. 다시 골라 주세요')).toBeTruthy();
    expect(screen.getByText('몇 시에 하세요?')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('저녁'));
    expect(screen.getByText('오늘 저녁 관리비 내기')).toBeTruthy(); // 고친 단계 → 바로 확인
  });

  it('실패 뒤 같은 내용으로 다시 누르면 같은 request_id', async () => {
    mockApi.createTodo
      .mockRejectedValueOnce(new ApiError(0, 'NETWORK', 'x'))
      .mockResolvedValue({ todoId: 't_9', nextAt: null, reminder: false });
    await fillUntilConfirm();
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('지금은 적지 못했어요. 다시 눌러 주세요.')).toBeTruthy();
    await fireEvent.press(screen.getByText('네'));
    expect(mockApi.createTodo.mock.calls[1][2]).toBe(mockApi.createTodo.mock.calls[0][2]);
  });

  it('이미 있으면 안내 + 그 할 일 보기 >', async () => {
    mockApi.createTodo.mockRejectedValue(new ApiError(409, 'DUPLICATE_TODO', 'x', { existing_todo_id: 't_2' }));
    await fillUntilConfirm();
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('혈압약은 이미 등록돼 있어요')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('그 할 일 보기'));
    expect(mockRouter.replace).toHaveBeenCalledWith({ pathname: '/senior/todos/[id]', params: { id: 't_2' } });
  });

  it('지난 날짜·시각이면 다시 고르게 언제 단계로', async () => {
    mockApi.createTodo.mockRejectedValue(new ApiError(400, 'INVALID_DATE', 'x'));
    await fillUntilConfirm();
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('이미 지난 날짜나 시각이에요. 다시 골라 주세요')).toBeTruthy();
    expect(screen.getByText('언제부터 하세요?')).toBeTruthy(); // 매일을 골라서 "언제부터"
    await fireEvent.press(screen.getByLabelText('내일'));
    expect(screen.getByText('이렇게 등록할까요?')).toBeTruthy(); // 고친 단계 → 바로 확인
    expect(screen.getByText('내일부터 매일 아침 혈압약')).toBeTruthy();
  });

  it('확인에서 아니요 → 바꿀 단계 고르기, 시각을 직접 고름', async () => {
    mockApi.createTodo.mockResolvedValue({ todoId: 't_9', nextAt: null, reminder: false });
    await fillUntilConfirm();
    await fireEvent.press(screen.getByText('아니요'));
    expect(screen.getByText('무엇을 고칠까요?')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('시각'));
    await fireEvent.press(screen.getByLabelText('시각 고르기'));
    await fireEvent.press(screen.getByLabelText('오후'));
    await fireEvent.press(screen.getByLabelText('3시'));
    await fireEvent.press(screen.getByLabelText('30분'));
    expect(screen.getByText('오후 3시 반')).toBeTruthy();
    await fireEvent.press(screen.getByText('이 시각으로'));
    expect(screen.getByText('매일 오후 3시 반 혈압약')).toBeTruthy();
    await fireEvent.press(screen.getByText('네'));
    expect(mockApi.createTodo.mock.calls[0][1]).toMatchObject({ time: '15:30', timeHint: null });
  });

  it('매주는 요일을 여러 개 고름', async () => {
    mockApi.createTodo.mockResolvedValue({ todoId: 't_9', nextAt: null, reminder: false });
    await render(<NewTodoScreen />);
    await fireEvent.changeText(screen.getByLabelText('할 일 이름'), '수영');
    await fireEvent.press(screen.getByLabelText('할 일'));
    await fireEvent.press(screen.getByText('다음'));
    await fireEvent.press(screen.getByLabelText('오늘'));
    await fireEvent.press(screen.getByLabelText('정하지 않음'));
    await fireEvent.press(screen.getByLabelText('매주 …'));
    await fireEvent.press(screen.getByLabelText('목요일'));
    await fireEvent.press(screen.getByLabelText('월요일'));
    expect(screen.getByText('매주 월·목요일')).toBeTruthy();
    await fireEvent.press(screen.getByText('다 골랐어요'));
    expect(screen.getByText('시간을 정하지 않아서 알림이 없어요')).toBeTruthy();
    await fireEvent.press(screen.getByText('네'));
    expect(mockApi.createTodo.mock.calls[0][1]).toMatchObject({ repeat: { freq: 'weekly', weekdays: ['MON', 'THU'] } });
  });
});

describe('T3 고치기', () => {
  it('시간 정하기(step=time): 그 단계만 묻고 바꾼 칸만 보냄', async () => {
    mockParams = { id: 't_1', step: 'time' };
    mockApi.fetchTodoDetail.mockResolvedValue(detail({ time: null, clock: null, nextAt: null }));
    mockApi.updateTodo.mockResolvedValue(
      detail({ time: null, timeHint: 'evening', clock: '18:00', nextAt: '2026-11-29T18:00:00+09:00' }),
    );
    await render(<EditTodoScreen />);
    await fireEvent.press(await screen.findByLabelText('저녁'));
    expect(screen.getByText('이렇게 고칠까요?')).toBeTruthy();
    expect(screen.getByText('내일 저녁 치과 예약')).toBeTruthy();
    await fireEvent.press(screen.getByText('네'));
    expect(mockApi.updateTodo).toHaveBeenCalledWith('u_123', 't_1', { time: null, timeHint: 'evening' });
    expect(await screen.findByText('✔ 고쳐 두었어요')).toBeTruthy();
    expect(screen.getByText('알림: 내일 오후 6시에 소리로 알려 드려요')).toBeTruthy();
  });

  it('아무것도 안 바꾸고 네 → 보내지 않고 "바뀐 것이 없어요"', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail());
    await render(<EditTodoScreen />);
    await fireEvent.press(await screen.findByLabelText('이름·종류'));
    await fireEvent.press(screen.getByText('다음'));
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('바뀐 것이 없어요')).toBeTruthy();
    expect(screen.queryByText('✔ 고쳐 두었어요')).toBeNull();
    expect(mockApi.updateTodo).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByText('돌아가기'));
    expect(mockRouter.back).toHaveBeenCalled();
  });

  it('이미 끝난 반복의 일정을 바꾸면(409 REPEAT_ENDED) 다시 누르라 하지 않고 새로 추가하게', async () => {
    mockParams = { id: 't_1', step: 'time' };
    mockApi.fetchTodoDetail.mockResolvedValue(detail({ time: null, clock: null, nextAt: null }));
    mockApi.updateTodo.mockRejectedValue(new ApiError(409, 'REPEAT_ENDED', 'x'));
    await render(<EditTodoScreen />);
    await fireEvent.press(await screen.findByLabelText('저녁'));
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('이미 끝난 되풀이라 날짜·시각·되풀이는 바꿀 수 없어요. 새로 추가해 주세요')).toBeTruthy();
    expect(screen.queryByText('지금은 적지 못했어요. 다시 눌러 주세요.')).toBeNull();
    await fireEvent.press(screen.getByLabelText('새로 추가하기'));
    expect(mockRouter.replace).toHaveBeenCalledWith({
      pathname: '/senior/todos/new',
      params: { title: '치과 예약', kind: 'appointment' },
    });
  });

  it('409 REPEAT_ENDED 뒤에는 처음 일정으로 되돌린 것을 알리고 네를 다시 누를 수 없음', async () => {
    mockParams = { id: 't_1', step: 'time' };
    mockApi.fetchTodoDetail.mockResolvedValue(detail({ time: null, clock: null, nextAt: null }));
    mockApi.updateTodo.mockRejectedValue(new ApiError(409, 'REPEAT_ENDED', 'x'));
    await render(<EditTodoScreen />);
    await fireEvent.press(await screen.findByLabelText('저녁'));
    await fireEvent.press(screen.getByText('네'));
    expect(await screen.findByText('일정은 처음대로 두었어요')).toBeTruthy();
    // 되돌린 카드에서 네를 또 누르면 "바뀐 것이 없어요"로 가서 방금 들은 안내와 달라짐 (#105 A 리뷰)
    expect(screen.queryByText('네')).toBeNull();
    expect(screen.getByLabelText('새로 추가하기')).toBeTruthy();
    expect(mockApi.updateTodo).toHaveBeenCalledTimes(1);
  });

  it('409 REPEAT_ENDED 뒤에 이름을 고치면 거절된 일정은 빼고 이름만 보냄', async () => {
    mockParams = { id: 't_1', step: 'time' };
    mockApi.fetchTodoDetail.mockResolvedValue(detail({ time: null, clock: null, nextAt: null }));
    mockApi.updateTodo
      .mockRejectedValueOnce(new ApiError(409, 'REPEAT_ENDED', 'x'))
      .mockResolvedValueOnce(detail({ title: '치과2', time: null, clock: null, nextAt: null }));
    await render(<EditTodoScreen />);
    await fireEvent.press(await screen.findByLabelText('저녁'));
    await fireEvent.press(screen.getByText('네'));
    await screen.findByText('이미 끝난 되풀이라 날짜·시각·되풀이는 바꿀 수 없어요. 새로 추가해 주세요');
    await fireEvent.press(screen.getByText('아니요'));
    await fireEvent.press(screen.getByLabelText('이름·종류'));
    await fireEvent.changeText(screen.getByLabelText('할 일 이름'), '치과2');
    await fireEvent.press(screen.getByText('다음'));
    await fireEvent.press(screen.getByText('네'));
    expect(mockApi.updateTodo).toHaveBeenLastCalledWith('u_123', 't_1', { title: '치과2' });
  });

  it('바꿀 단계 고르기 → 이름만 바꿈', async () => {
    mockApi.fetchTodoDetail.mockResolvedValue(detail());
    mockApi.updateTodo.mockResolvedValue(detail({ title: '치과' }));
    await render(<EditTodoScreen />);
    expect(await screen.findByText('무엇을 고칠까요?')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('이름·종류'));
    await fireEvent.changeText(screen.getByLabelText('할 일 이름'), '치과');
    await fireEvent.press(screen.getByText('다음'));
    await fireEvent.press(screen.getByText('네'));
    expect(mockApi.updateTodo).toHaveBeenCalledWith('u_123', 't_1', { title: '치과' });
  });
});
