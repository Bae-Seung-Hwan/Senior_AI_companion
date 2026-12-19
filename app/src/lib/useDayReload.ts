import { useEffect } from 'react';
import { AppState } from 'react-native';

import { msUntilNextDay } from '@/lib/speech';

/**
 * "오늘"·"내일"을 보여 주는 화면: 자정이 지나거나 앱으로 돌아오면 다시 불러옴.
 * 폰이 잠긴 동안에는 타이머가 멈출 수 있어서 앱이 앞으로 올 때도 봄
 */
export function useDayReload(reload: () => void): void {
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const schedule = () => {
      timer = setTimeout(() => {
        reload();
        schedule();
      }, msUntilNextDay());
    };
    schedule();
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') reload();
    });
    return () => {
      clearTimeout(timer);
      sub?.remove();
    };
  }, [reload]);
}
