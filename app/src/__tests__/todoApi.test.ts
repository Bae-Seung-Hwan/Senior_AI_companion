import { createTodo, deleteTodo, fetchTodoDetail, updateTodo } from '@/api/b';
import { ApiError } from '@/api/http';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function respond(status: number, body: unknown) {
  const fn = jest.fn().mockResolvedValue({ ok: status < 400, status, json: async () => body });
  globalThis.fetch = fn;
  return fn;
}

const row = {
  todo_id: 't_1',
  kind: 'medication',
  title: '혈압약',
  date: '2026-11-20',
  time: null,
  time_hint: 'morning',
  repeat: { freq: 'daily', weekdays: null },
  source_type: 'voice',
  clock: '08:00',
  next_at: '2026-11-29T08:00:00+09:00',
  reminder: true,
  today: {
    occurrence_date: '2026-11-28',
    at: '2026-11-28T08:00:00+09:00',
    completed: true,
    completed_at: '2026-11-28T08:05:00+09:00',
  },
  week: [{ date: '2026-11-23', occurs: true, completed: true }],
  spoken: { original_text: '혈압약은 매일 아침 먹어야 해요', said_on: '2026-11-20' },
};

it('fetchTodoDetail: 화면에 쓰는 모양으로 (B GET /senior/todos/{id})', async () => {
  const fetchMock = respond(200, row);
  await expect(fetchTodoDetail('u_123', 't_1')).resolves.toEqual({
    todoId: 't_1',
    kind: 'medication',
    title: '혈압약',
    date: '2026-11-20',
    time: null,
    timeHint: 'morning',
    repeat: { freq: 'daily', weekdays: null },
    sourceType: 'voice',
    clock: '08:00',
    nextAt: '2026-11-29T08:00:00+09:00',
    reminder: true,
    today: { occurrenceDate: '2026-11-28', at: '2026-11-28T08:00:00+09:00', completedAt: '2026-11-28T08:05:00+09:00' },
    week: [{ date: '2026-11-23', occurs: true, completed: true }],
    spoken: { originalText: '혈압약은 매일 아침 먹어야 해요', saidOn: '2026-11-20' },
  });
  expect(fetchMock.mock.calls[0][0]).toMatch(/\/senior\/todos\/t_1\?user_id=u_123$/);
});

it('fetchTodoDetail: reminder가 없으면(알림 전 B) false로 봄', async () => {
  const { reminder: _, ...old } = row;
  respond(200, old);
  await expect(fetchTodoDetail('u_123', 't_1')).resolves.toMatchObject({ reminder: false });
});

it('fetchTodoDetail: 오늘 회차를 안 끝냈으면 completedAt null', async () => {
  respond(200, { ...row, today: { ...row.today, completed: false, completed_at: null } });
  await expect(fetchTodoDetail('u_123', 't_1')).resolves.toMatchObject({ today: { completedAt: null } });
});

it('fetchTodoDetail: 없는 할 일(TODO_NOT_FOUND)만 null, 다른 404는 오류', async () => {
  respond(404, { error: { code: 'TODO_NOT_FOUND', message: 'x' } });
  await expect(fetchTodoDetail('u_123', 't_x')).resolves.toBeNull();
  respond(404, { detail: 'Not Found' });
  await expect(fetchTodoDetail('u_123', 't_x')).rejects.toBeInstanceOf(ApiError);
});

it('createTodo: 명세 1 칸 이름으로 보냄', async () => {
  const fetchMock = respond(201, {
    todo_id: 't_9',
    title: '치과 예약',
    next_at: '2026-11-29T15:30:00+09:00',
    reminder: true,
  });
  const out = await createTodo(
    'u_123',
    { kind: 'appointment', title: '치과 예약', date: '2026-11-29', time: '15:30', timeHint: null, repeat: null },
    'req-1',
  );
  expect(out).toEqual({ todoId: 't_9', nextAt: '2026-11-29T15:30:00+09:00', reminder: true });
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toMatch(/\/senior\/todos$/);
  expect(init.method).toBe('POST');
  expect(JSON.parse(init.body)).toEqual({
    request_id: 'req-1',
    user_id: 'u_123',
    kind: 'appointment',
    title: '치과 예약',
    date: '2026-11-29',
    time: '15:30',
    time_hint: null,
    repeat: null,
  });
});

it('createTodo: 409 DUPLICATE_TODO의 existing_todo_id를 오류에 담음', async () => {
  respond(409, { error: { code: 'DUPLICATE_TODO', message: '이미 있음', existing_todo_id: 't_1' } });
  const err = await createTodo(
    'u_123',
    {
      kind: 'medication',
      title: '혈압약',
      date: '2026-11-28',
      time: null,
      timeHint: 'morning',
      repeat: { freq: 'daily' },
    },
    'req-2',
  ).catch((e: unknown) => e);
  expect(err).toBeInstanceOf(ApiError);
  expect(err).toMatchObject({ status: 409, code: 'DUPLICATE_TODO', detail: { existing_todo_id: 't_1' } });
});

it('updateTodo: 바꾼 칸만, 시각을 바꾸면 time·time_hint 둘 다', async () => {
  const fetchMock = respond(200, { ...row, time: '07:30', time_hint: null, clock: '07:30' });
  const out = await updateTodo('u_123', 't_1', { time: '07:30' });
  expect(out.clock).toBe('07:30');
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toMatch(/\/senior\/todos\/t_1$/);
  expect(init.method).toBe('PATCH');
  expect(JSON.parse(init.body)).toEqual({ user_id: 'u_123', time: '07:30', time_hint: null });

  await updateTodo('u_123', 't_1', { title: '고혈압약' });
  expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ user_id: 'u_123', title: '고혈압약' });
});

it('deleteTodo: DELETE ?user_id=', async () => {
  const fetchMock = respond(200, { todo_id: 't_1', deleted: true });
  await deleteTodo('u_123', 't_1');
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toMatch(/\/senior\/todos\/t_1\?user_id=u_123$/);
  expect(init.method).toBe('DELETE');
});
