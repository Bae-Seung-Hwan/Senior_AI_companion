import { useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';

export type LoadState<T> = { status: 'loading' } | { status: 'error' } | { status: 'ok'; data: T };

/**
 * 다음 상태. 순수 함수라 테스트에서 바로 씀.
 * - 이미 목록이 보이는데(`ok`) 다시 불러오기가 실패하면 **보이던 목록을 그대로 둡니다**.
 *   화면에 돌아올 때나 끝냄 뒤에 조용히 다시 받는 것이라, 실패했다고 목록 전체를 "불러오지 못했어요"로
 *   바꾸면 어르신은 방금 한 일이 안 된 줄 압니다 (#83·#85 A 리뷰)
 */
export function nextLoadState<T>(prev: LoadState<T>, result: { ok: true; data: T } | { ok: false }): LoadState<T> {
  if (result.ok) return { status: 'ok', data: result.data };
  return prev.status === 'ok' ? prev : { status: 'error' };
}

/**
 * [상태, 다시 불러오기, stale(다시 받기가 실패해 보이는 값이 예전 것), checking(보이는 값을 둔 채 다시 받는 중)].
 *
 * 화면이 보일 때마다 다시 불러옴 (#77 T1: 말로 등록하고 돌아오면 새 할 일이 이미 있어야 함).
 * 처음 불러오기가 실패하면 status "error" → 화면은 "다시 불러오기" 버튼을 보여 줌.
 *
 * **마지막에 시작한 요청의 결과만** 반영합니다. 다시 불러오기를 연달아 부르면 응답이 시작한 순서와
 * 다르게 올 수 있어서, 먼저 시작한 요청이 늦게 와서 새 목록을 덮지 않게 합니다 (#85 A 리뷰 1번).
 *
 * `onLoaded`는 그렇게 **받아들인 결과**에만 불립니다 (버린 결과·실패에는 안 불림). 받아 온 뒤에 할 일
 * (G5 "열어 본 기록")을 `load` 안에서 하면 버려질 예전 요청에서도 돌아서 여기로 둡니다 (#86 A 재리뷰).
 * 바뀔 때마다 다시 불러오므로 `useCallback`으로 감싸서 넘깁니다.
 */
export function useLoad<T>(
  load: () => Promise<T>,
  onLoaded?: (data: T) => void,
): [LoadState<T>, () => () => void, boolean, boolean] {
  const [state, setState] = useState<LoadState<T>>({ status: 'loading' });
  // 보이던 목록을 둔 채 다시 불러오기가 실패했는지. 지금 상태를 말하는 화면(R1 공유 표시)이 옛 값을 지금처럼 말하지 않게
  const [stale, setStale] = useState(false);
  // 보이던 목록을 둔 채 다시 받는 중인지. 받기 전에는 보이는 값이 지금 값인지 모름 (R1 공유 표시는 "확인 중"으로)
  const [checking, setChecking] = useState(false);
  const shown = useRef(false);
  const latest = useRef(0);
  const run = useCallback(() => {
    const id = ++latest.current;
    setState((s) => (s.status === 'ok' ? s : { status: 'loading' }));
    if (shown.current) {
      // 다시 받는 중에는 "확인하지 못했어요"(지난 실패)가 아니라 "확인하고 있어요"
      setChecking(true);
      setStale(false);
    }
    load().then(
      (data) => {
        if (id !== latest.current) return;
        shown.current = true;
        setState((s) => nextLoadState(s, { ok: true, data }));
        setStale(false);
        setChecking(false);
        onLoaded?.(data);
      },
      () => {
        if (id !== latest.current) return;
        setState((s) => nextLoadState(s, { ok: false }));
        setStale(true);
        setChecking(false);
      },
    );
    return () => {
      // 화면을 떠나면 아직 오지 않은 결과는 버림
      if (id === latest.current) {
        latest.current++;
        setChecking(false);
      }
    };
  }, [load, onLoaded]);
  useFocusEffect(run);
  return [state, run, stale, checking];
}
