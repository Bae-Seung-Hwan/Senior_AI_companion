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
 * 누른 표시는 **새 목록에 그 회차가 끝난 것(`completedAt`)으로 나올 때** 지웁니다 (그 뒤로는 서버 값).
 * 다른 회차를 끝낸 뒤 다시 받은 목록이 이 회차를 적기 전에 만든 것이어도 방금 끝낸 표시가 사라지지 않게 (#85 A 리뷰 1번).
 * 실패 안내도 새 목록에 끝난 것으로 나오면 지웁니다 (다른 곳에서 끝냈거나 늦게라도 기록된 경우).
 * 다시 불러오기 자체는 `useLoad`가 마지막 요청만 반영합니다.
 */
export function useTodoDone(userId: string, todos: Todo[], { complete = completeTodo, onSaved }: Options = {}) {
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [failed, setFailed] = useState<Record<string, true>>({});
  const [seen, setSeen] = useState(todos);

  // 새 목록을 받으면 거기서 끝난 것으로 나온 회차만 서버 값으로 넘김 (React 문서의 "props가 바뀔 때 state 맞추기")
  if (seen !== todos) {
    setSeen(todos);
    const doneOnServer = new Set(todos.filter((t) => t.completedAt).map(todoKey));
    setMarks((m) => Object.fromEntries(Object.entries(m).filter(([k, v]) => v.pending || !doneOnServer.has(k))));
    setFailed((f) => Object.fromEntries(Object.entries(f).filter(([k]) => !doneOnServer.has(k))));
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
