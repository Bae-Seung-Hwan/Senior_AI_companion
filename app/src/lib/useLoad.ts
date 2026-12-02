import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';

type State<T> = { status: 'loading' } | { status: 'error' } | { status: 'ok'; data: T };

/**
 * 화면이 보일 때마다 다시 불러옴 (#77 T1: 말로 등록하고 돌아오면 새 할 일이 이미 있어야 함).
 * 실패하면 status "error" → 화면은 "다시 불러오기" 버튼을 보여 줌.
 */
export function useLoad<T>(load: () => Promise<T>): [State<T>, () => void] {
  const [state, setState] = useState<State<T>>({ status: 'loading' });
  const run = useCallback(() => {
    let alive = true;
    setState((s) => (s.status === 'ok' ? s : { status: 'loading' }));
    load().then(
      (data) => alive && setState({ status: 'ok', data }),
      () => alive && setState({ status: 'error' }),
    );
    return () => {
      alive = false;
    };
  }, [load]);
  useFocusEffect(run);
  return [state, run];
}
