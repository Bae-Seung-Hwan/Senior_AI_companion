import { nextLoadState, type LoadState } from '@/lib/useLoad';

it('처음 불러오기가 실패하면 오류', () => {
  expect(nextLoadState<number[]>({ status: 'loading' }, { ok: false })).toEqual({ status: 'error' });
});

it('이미 목록이 보이면 다시 불러오기가 실패해도 목록을 그대로 둠', () => {
  const shown: LoadState<number[]> = { status: 'ok', data: [1, 2] };
  expect(nextLoadState(shown, { ok: false })).toBe(shown);
});

it('성공하면 새 목록', () => {
  expect(nextLoadState<number[]>({ status: 'ok', data: [1] }, { ok: true, data: [2] })).toEqual({ status: 'ok', data: [2] });
});
