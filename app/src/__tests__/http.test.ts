import { ApiError, getJson, sendJson } from '@/api/http';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
  jest.useRealTimers();
});

function respond(status: number, body: unknown) {
  globalThis.fetch = jest.fn().mockResolvedValue({ ok: status < 400, status, json: async () => body });
}

it('정상 응답은 본문 그대로', async () => {
  respond(200, { todos: [] });
  await expect(getJson('http://x/todos')).resolves.toEqual({ todos: [] });
});

it('명세 공통 에러 형식은 code·message로', async () => {
  respond(404, { error: { code: 'USER_NOT_FOUND', message: '없는 사용자' } });
  await expect(getJson('http://x/users/u_unknown')).rejects.toMatchObject({
    status: 404,
    code: 'USER_NOT_FOUND',
    message: '없는 사용자',
  });
});

it('본문이 JSON이 아니어도 상태 코드로', async () => {
  globalThis.fetch = jest.fn().mockResolvedValue({ ok: false, status: 502, json: async () => { throw new Error('html'); } });
  await expect(getJson('http://x')).rejects.toMatchObject({ status: 502, code: 'HTTP_ERROR' });
});

it('연결 실패는 NETWORK', async () => {
  globalThis.fetch = jest.fn().mockRejectedValue(new TypeError('Network request failed'));
  const err = await getJson('http://x').catch((e: unknown) => e);
  expect(err).toBeInstanceOf(ApiError);
  expect(err).toMatchObject({ status: 0, code: 'NETWORK' });
});

it('시간이 지나면 요청을 끊고 NETWORK', async () => {
  jest.useFakeTimers();
  globalThis.fetch = jest.fn(
    (_url: string, init: { signal: AbortSignal }) =>
      new Promise((_resolve, reject) => init.signal.addEventListener('abort', () => reject(new Error('aborted')))),
  ) as unknown as typeof fetch;
  const pending = getJson('http://x', 1000);
  jest.advanceTimersByTime(1000);
  await expect(pending).rejects.toMatchObject({ code: 'NETWORK' });
});

it('헤더가 온 뒤 본문이 멈춰도 시간이 지나면 NETWORK', async () => {
  jest.useFakeTimers();
  globalThis.fetch = jest.fn().mockResolvedValue({ ok: true, status: 200, json: () => new Promise(() => {}) });
  const pending = getJson('http://x', 1000);
  await Promise.resolve();
  await Promise.resolve();
  jest.advanceTimersByTime(1000);
  await expect(pending).rejects.toMatchObject({ code: 'NETWORK' });
});

it('sendJson은 메서드·JSON 본문을 보내고 에러 형식은 같음', async () => {
  respond(400, { error: { code: 'INVALID_DATE', message: '오늘 회차만' } });
  await expect(sendJson('POST', 'http://x/senior/todos/t_001/completions', { a: 1 })).rejects.toMatchObject({
    status: 400,
    code: 'INVALID_DATE',
  });
  const [, init] = (globalThis.fetch as jest.Mock).mock.calls[0];
  expect(init).toMatchObject({ method: 'POST', body: '{"a":1}' });
  expect(init.headers['Content-Type']).toBe('application/json');
});

it('sendJson 연결 실패도 NETWORK', async () => {
  globalThis.fetch = jest.fn().mockRejectedValue(new TypeError('Network request failed'));
  await expect(sendJson('DELETE', 'http://x')).rejects.toMatchObject({ status: 0, code: 'NETWORK' });
});
