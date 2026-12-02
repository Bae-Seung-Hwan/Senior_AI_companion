import { useCallback, useState } from 'react';
import { AccessibilityInfo } from 'react-native';

import { completeTodo, type Todo } from '@/api/b';
import { DONE_FAILED, doneSpoken, newRequestId, nowWallClock, todoKey } from '@/lib/todoDone';

type Mark = { completedAt: string; pending: boolean };

type Options = {
  complete?: typeof completeTodo;
  /** 기록이 된 뒤 목록을 다시 받아 오기 (서버 값으로 맞춤) */
  onSaved?: () => void;
};

/**
 * T1 끝냄 버튼. 누르면 **기다리지 않고 바로** "✔ 먹었어요"로 바꾸고, 서버 기록이 실패하면 되돌린 뒤
 * 그 줄에 "지금은 적지 못했어요. 다시 눌러 주세요."를 보여 줍니다.
 *
 * 누른 표시는 새 목록을 받을 때까지만 둡니다 (기다리는 중인 것은 계속). 그 뒤로는 서버 값을 그대로 씀.
 */
export function useTodoDone(userId: string, todos: Todo[], { complete = completeTodo, onSaved }: Options = {}) {
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [failed, setFailed] = useState<Record<string, true>>({});
  const [seen, setSeen] = useState(todos);

  // 새 목록을 받으면 그 목록이 맞음. 아직 기다리는 것만 남김 (React 문서의 "props가 바뀔 때 state 맞추기")
  if (seen !== todos) {
    setSeen(todos);
    setMarks((m) => Object.fromEntries(Object.entries(m).filter(([, v]) => v.pending)));
  }

  const completedAt = (todo: Todo): string | null => marks[todoKey(todo)]?.completedAt ?? todo.completedAt;
  const hasFailed = (todo: Todo): boolean => failed[todoKey(todo)] === true;

  const press = useCallback(
    async (todo: Todo) => {
      const key = todoKey(todo);
      setFailed(({ [key]: _, ...rest }) => rest);
      setMarks((m) => ({ ...m, [key]: { completedAt: nowWallClock(), pending: true } }));
      try {
        const at = await complete(userId, todo, newRequestId());
        setMarks((m) => ({ ...m, [key]: { completedAt: at, pending: false } }));
        AccessibilityInfo.announceForAccessibility(doneSpoken(todo));
        onSaved?.();
      } catch {
        setMarks(({ [key]: _, ...rest }) => rest);
        setFailed((f) => ({ ...f, [key]: true }));
        AccessibilityInfo.announceForAccessibility(DONE_FAILED);
      }
    },
    [userId, complete, onSaved],
  );

  return { completedAt, hasFailed, press };
}
