import { act, renderHook } from '@testing-library/react-native';

import { useLoad } from '@/lib/useLoad';

jest.mock('expo-router', () => ({
  // 화면에 보일 때 한 번 부르는 것으로 흉내
  useFocusEffect: (run: () => void) => {
    jest.requireActual('react').useEffect(run, []);
  },
}));

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

it('먼저 시작한 요청이 늦게 와도 마지막 요청의 결과만 반영', async () => {
  const calls: ReturnType<typeof deferred<string>>[] = [];
  const load = () => {
    const d = deferred<string>();
    calls.push(d);
    return d.promise;
  };
  const { result } = await renderHook(() => useLoad(load));
  await act(async () => calls[0].resolve('첫 목록'));
  expect(result.current[0]).toEqual({ status: 'ok', data: '첫 목록' });

  await act(async () => result.current[1]()); // R1
  await act(async () => result.current[1]()); // R2
  await act(async () => calls[2].resolve('R2 목록'));
  await act(async () => calls[1].resolve('R1 목록 (낡음)'));
  expect(result.current[0]).toEqual({ status: 'ok', data: 'R2 목록' });
});

it('다시 불러오기가 실패해도 보이던 목록을 둠', async () => {
  const calls: ReturnType<typeof deferred<string>>[] = [];
  const load = () => {
    const d = deferred<string>();
    calls.push(d);
    return d.promise;
  };
  const { result } = await renderHook(() => useLoad(load));
  await act(async () => calls[0].resolve('목록'));
  expect(result.current[3]).toBe(false); // 처음 받을 때는 "다시 받는 중"이 아님
  await act(async () => result.current[1]());
  expect(result.current[3]).toBe(true); // 보이는 목록을 둔 채 다시 받는 중
  await act(async () => calls[1].reject(new Error('network')));
  expect(result.current[3]).toBe(false);
  expect(result.current[0]).toEqual({ status: 'ok', data: '목록' });
  // 보이는 목록이 예전 값이라는 표시. 다음에 받아 오면 풀림
  expect(result.current[2]).toBe(true);
  await act(async () => result.current[1]());
  // 다시 받는 중에는 지난 실패가 아니라 확인 중
  expect([result.current[2], result.current[3]]).toEqual([false, true]);
  await act(async () => calls[2].resolve('새 목록'));
  expect(result.current[0]).toEqual({ status: 'ok', data: '새 목록' });
  expect(result.current[2]).toBe(false);
});
