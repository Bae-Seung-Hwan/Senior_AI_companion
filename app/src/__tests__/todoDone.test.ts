import { completeTodo, fetchTodos, undoTodoDone } from '@/api/b';
import { msUntilNextDay } from '@/lib/speech';
import { DONE_WORD, doneLabel, doneSpoken, newRequestId, nowWallClock, todoKey, whenLabel } from '@/lib/todoDone';

describe('끝냄 말 (#77 T1 표)', () => {
  it('종류별 버튼', () => {
    expect(DONE_WORD).toEqual({ medication: '먹었어요', appointment: '다녀왔어요', task: '했어요' });
  });

  it('약만 끝낸 시각을 붙임', () => {
    expect(doneLabel('medication', '2026-12-02T08:05:00+09:00')).toBe('✔ 먹었어요 · 오전 8시 5분');
    expect(doneLabel('appointment', '2026-12-02T16:40:00+09:00')).toBe('✔ 다녀왔어요');
    expect(doneLabel('task', '2026-12-02T10:00:00+09:00')).toBe('✔ 했어요');
  });

  it('끝낸 시각은 기기 시간대로 바꾸지 않음', () => {
    expect(doneLabel('medication', '2026-12-02T21:30:00+00:00')).toBe('✔ 먹었어요 · 오후 9시 반');
    expect(doneLabel('medication', '2026-12-02T00:05:12')).toBe('✔ 먹었어요 · 밤 12시 5분');
  });

  it('끝낸 뒤 들려줄 말', () => {
    expect(doneSpoken({ kind: 'medication', title: '혈압약' })).toBe('혈압약, 드신 걸로 적어 둘게요.');
    expect(doneSpoken({ kind: 'appointment', title: '치과 예약' })).toBe('치과 예약, 다녀오신 걸로 적어 둘게요.');
    expect(doneSpoken({ kind: 'task', title: '관리비 내기' })).toBe('관리비 내기, 하신 걸로 적어 둘게요.');
  });
});

describe('회차·시각·request_id', () => {
  it('반복 할 일은 날짜마다 다른 회차', () => {
    expect(todoKey({ todoId: 't_001', occurrenceDate: '2026-12-02' })).not.toBe(
      todoKey({ todoId: 't_001', occurrenceDate: '2026-12-03' }),
    );
  });

  it('지금 시각은 한국 벽시계로', () => {
    expect(nowWallClock('Asia/Seoul', new Date('2026-12-01T23:05:09Z'))).toBe('2026-12-02T08:05:09');
    expect(nowWallClock('Asia/Seoul', new Date('2026-12-02T15:00:00Z'))).toBe('2026-12-03T00:00:00');
  });

  it('request_id는 누를 때마다 다른 UUID', () => {
    const a = newRequestId();
    expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(newRequestId()).not.toBe(a);
  });

  it('crypto.randomUUID가 없어도 UUID', () => {
    const real = globalThis.crypto;
    Object.defineProperty(globalThis, 'crypto', { value: undefined, configurable: true });
    try {
      expect(newRequestId()).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    } finally {
      Object.defineProperty(globalThis, 'crypto', { value: real, configurable: true });
    }
  });
});

describe('B 앱 API 호출 모양 (todo mock)', () => {
  const realFetch = globalThis.fetch;
  afterEach(() => {
    globalThis.fetch = realFetch;
  });

  function respond(body: unknown) {
    const fn = jest.fn().mockResolvedValue({ ok: true, status: 200, json: async () => body });
    globalThis.fetch = fn;
    return fn;
  }

  it('오늘 회차 목록', async () => {
    const fn = respond({
      date: '2026-12-02',
      todos: [
        {
          todo_id: 't_001', kind: 'medication', title: '혈압약', occurrence_date: '2026-12-02',
          time: null, time_hint: 'morning', repeat: { freq: 'daily', weekdays: null },
          at: '2026-12-02T08:00:00+09:00', completed: true, completed_at: '2026-12-02T08:05:00+09:00',
        },
        {
          todo_id: 't_002', kind: 'task', title: '관리비 내기', occurrence_date: '2026-12-02',
          time: null, time_hint: null, repeat: null, at: null, completed: false, completed_at: null,
        },
      ],
    });
    const todos = await fetchTodos('u_123');
    expect(fn.mock.calls[0][0]).toBe('http://127.0.0.1:8045/senior/todos?user_id=u_123');
    expect(todos).toEqual([
      {
        todoId: 't_001', kind: 'medication', title: '혈압약', occurrenceDate: '2026-12-02',
        at: '2026-12-02T08:00:00+09:00', timeHint: 'morning', repeat: { freq: 'daily', weekdays: null },
        completedAt: '2026-12-02T08:05:00+09:00',
      },
      {
        todoId: 't_002', kind: 'task', title: '관리비 내기', occurrenceDate: '2026-12-02',
        at: null, timeHint: null, repeat: null, completedAt: null,
      },
    ]);
  });

  it('날짜를 주면 그날 회차', async () => {
    const fn = respond({ date: '2026-12-03', todos: [] });
    await fetchTodos('u_123', '2026-12-03');
    expect(fn.mock.calls[0][0]).toBe('http://127.0.0.1:8045/senior/todos?user_id=u_123&date=2026-12-03');
  });

  it('끝냄은 회차·request_id·source "tap"으로 POST', async () => {
    const fn = respond({ completed: true, completed_at: '2026-12-02T08:05:00+09:00' });
    const at = await completeTodo('u_123', { todoId: 't_001', occurrenceDate: '2026-12-02' }, 'rid-1');
    expect(at).toBe('2026-12-02T08:05:00+09:00');
    const [url, init] = fn.mock.calls[0];
    expect(url).toBe('http://127.0.0.1:8045/senior/todos/t_001/completions');
    expect(init.method).toBe('POST');
    expect(init.headers['Content-Type']).toBe('application/json');
    expect(JSON.parse(init.body)).toEqual({
      request_id: 'rid-1', user_id: 'u_123', occurrence_date: '2026-12-02', source: 'tap',
    });
  });

  it('되돌리기는 DELETE', async () => {
    const fn = respond({ completed: false });
    await undoTodoDone('u_123', { todoId: 't_001', occurrenceDate: '2026-12-02' });
    const [url, init] = fn.mock.calls[0];
    expect(url).toBe('http://127.0.0.1:8045/senior/todos/t_001/completions/2026-12-02?user_id=u_123');
    expect(init.method).toBe('DELETE');
    expect(init.body).toBeUndefined();
  });
});

describe('줄 위의 작은 글씨 (whenLabel)', () => {
  it.each([
    [{ repeat: { freq: 'daily' as const }, at: '2026-12-02T08:00:00+09:00', timeHint: 'morning' as const }, '매일 아침 (오전 8시)'],
    [{ repeat: null, at: '2026-12-02T15:30:00+09:00', timeHint: null }, '오후 3시 반'],
    [{ repeat: { freq: 'daily' as const }, at: null, timeHint: null }, '매일'],
    [{ repeat: { freq: 'weekly' as const, weekdays: ['MON'] }, at: null, timeHint: null }, '매주 월요일'],
    [{ repeat: null, at: null, timeHint: null }, '알림 없음'],
  ])('%j → %s', (todo, expected) => {
    expect(whenLabel(todo)).toBe(expected);
  });
});

it('msUntilNextDay: 한국 시각 다음 날 0시 + 1초', () => {
  expect(msUntilNextDay(Date.parse('2026-12-02T23:59:00+09:00'))).toBe(61_000);
  expect(msUntilNextDay(Date.parse('2026-12-02T00:00:00+09:00'))).toBe(24 * 3600_000 + 1000);
});
