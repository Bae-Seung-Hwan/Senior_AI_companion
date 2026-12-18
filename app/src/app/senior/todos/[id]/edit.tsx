import { router, Stack, useLocalSearchParams } from 'expo-router';
import { useCallback } from 'react';

import { fetchTodoDetail, type TodoDetail, type TodoFields, updateTodo } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { type Step, TodoWizard } from '@/components/TodoWizard';
import { Txt } from '@/components/Txt';
import { firstParam } from '@/lib/params';
import { changedFields } from '@/lib/todoText';
import { useLoad } from '@/lib/useLoad';

const STEPS: Step[] = ['what', 'when', 'time', 'repeat'];

/**
 * T3 고치기 (#46, 구성안 T3). B `PATCH /senior/todos/{id}` (알림은 B가 다시 예약).
 * `step` 파라미터가 있으면 그 단계부터 (T1·T2 "시간 정하기 >"는 step=time).
 */
export default function EditTodoScreen() {
  const params = useLocalSearchParams<{ id: string | string[]; step?: string | string[] }>();
  const id = firstParam(params.id);
  const step = firstParam(params.step) as Step;
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchTodoDetail(userId, id), [userId, id]);
  const [state, reload] = useLoad(load);

  return (
    <>
      <Stack.Screen options={{ title: step === 'time' ? '시간 정하기' : '고치기' }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' &&
          (state.data ? (
            <Edit todo={state.data} userId={userId} startStep={STEPS.includes(step) ? step : undefined} />
          ) : (
            <>
              <Txt variant="large">이 할 일을 찾지 못했어요. 지웠을 수도 있어요.</Txt>
              <BigButton label="오늘 할 일로" onPress={() => router.dismissTo('/senior/todos')} />
            </>
          ))}
      </Screen>
    </>
  );
}

function Edit({ todo, userId, startStep }: { todo: TodoDetail; userId: string; startStep?: Step }) {
  const before: TodoFields = {
    kind: todo.kind,
    title: todo.title,
    date: todo.date,
    time: todo.time,
    timeHint: todo.timeHint,
    repeat: todo.repeat,
  };
  const save = async (after: TodoFields) => {
    const changes = changedFields(before, after);
    // 바뀐 것이 없으면 보내지 않고 "바뀐 것이 없어요" (#96 A 리뷰)
    if (Object.keys(changes).length === 0) return 'unchanged' as const;
    const saved = await updateTodo(userId, todo.todoId, changes);
    return { nextAt: saved.nextAt, reminder: saved.reminder };
  };
  return <TodoWizard mode="edit" initial={before} startStep={startStep} save={save} />;
}
