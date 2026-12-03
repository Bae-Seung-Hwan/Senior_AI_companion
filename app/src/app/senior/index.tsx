import { useCallback, useEffect } from 'react';
import { View } from 'react-native';

import { fetchTodos, type Todo } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { msUntilNextDay, todayIn } from '@/lib/speech';
import { DONE_FAILED, DONE_WORD, doneLabel, todoKey, whenLabel } from '@/lib/todoDone';
import { useLoad } from '@/lib/useLoad';
import { useTodoDone } from '@/lib/useTodoDone';

const NO_TODOS: Todo[] = [];

/**
 * T1 오늘 할 일 (#46, 구성안 `docs/screens/senior-todos.md`).
 * 목록 + 끝냄 버튼("먹었어요"·"다녀왔어요"·"했어요"). 읽어 주기, 말로 추가하기(A #19), 내일 보기는 다음에 붙입니다.
 */
export default function SeniorTodos() {
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchTodos(userId), [userId]);
  const [state, reload] = useLoad(load);
  const done = useTodoDone(userId, state.status === 'ok' ? state.data : NO_TODOS, { onSaved: reload });

  // 화면을 켜 둔 채 자정이 지나면 새 날의 목록을 받음. 안 그러면 날짜만 바뀌어 버튼이 설명 없이 사라짐 (#85 A 리뷰)
  useEffect(() => {
    const timer = setTimeout(reload, msUntilNextDay());
    return () => clearTimeout(timer);
  }, [reload, state]);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;

  // B가 시각 순으로 주지만 화면에서도 한 번 더 (끝내도 자리를 옮기지 않음: 순서는 시각으로만 정함).
  // 글자가 아니라 시각 값으로 정렬 (시간대 표기가 섞여도 순서가 맞게)
  const timed = state.data.filter((t) => t.at).sort((a, b) => Date.parse(a.at!) - Date.parse(b.at!));
  const untimed = state.data.filter((t) => !t.at);
  const today = todayIn();

  if (state.data.length === 0) {
    return (
      <Screen>
        <Txt variant="large">오늘은 정해 둔 일이 없어요</Txt>
      </Screen>
    );
  }

  const row = (t: Todo) => (
    <TodoRow
      key={todoKey(t)}
      todo={t}
      completedAt={done.completedAt(t)}
      // 오늘 회차만 끝낼 수 있음 (내일 것을 미리 끝낸 것으로 적지 않게, #77 T1)
      canComplete={t.occurrenceDate === today}
      failed={done.hasFailed(t)}
      onDone={() => void done.press(t)}
    />
  );

  return (
    <Screen>
      {timed.map(row)}
      {untimed.length > 0 && (
        <View style={{ gap: 16, marginTop: 8 }}>
          <Txt variant="large">시간 안 정한 일</Txt>
          {untimed.map(row)}
        </View>
      )}
    </Screen>
  );
}

type RowProps = {
  todo: Todo;
  completedAt: string | null;
  canComplete: boolean;
  failed: boolean;
  onDone: () => void;
};

/**
 * 할 일 한 줄. 끝내면 버튼 자리에 "✔ 먹었어요 · 오전 8시 5분"만 바뀜.
 * 줄을 긋거나 흐리게 하지 않고, 시각이 지났는데 안 끝낸 것에도 아무 표시를 더하지 않습니다 (#77 T1 규칙).
 */
function TodoRow({ todo, completedAt, canComplete, failed, onDone }: RowProps) {
  const when = whenLabel(todo);
  return (
    <Card>
      <Txt variant="secondary">{when}</Txt>
      <Txt variant="large">{todo.title}</Txt>
      {completedAt ? (
        <Txt variant="large">{doneLabel(todo.kind, completedAt)}</Txt>
      ) : (
        canComplete && (
          <BigButton label={DONE_WORD[todo.kind]} hint={`${todo.title}, 끝낸 걸로 적어요`} onPress={onDone} />
        )
      )}
      {failed && <Txt>{DONE_FAILED}</Txt>}
    </Card>
  );
}

