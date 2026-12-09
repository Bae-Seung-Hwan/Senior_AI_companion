import { Stack, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';

import { createTodo, type TodoKind } from '@/api/b';
import { Api } from '@/api/config';
import { Screen } from '@/components/Screen';
import { type Draft, TodoWizard } from '@/components/TodoWizard';
import { todayIn } from '@/lib/speech';

const KINDS: readonly string[] = ['medication', 'appointment', 'task'] satisfies TodoKind[];

/**
 * T3 손으로 추가하기 (#46, 구성안 T3). B `POST /senior/todos` (`source_type: "manual"`).
 * 끝난 반복을 고치다 "새로 추가하기"로 오면 이름·종류(`title`·`kind`)를 받아서 채워 둠
 */
export default function NewTodoScreen() {
  const userId = Api.demoSeniorId;
  const params = useLocalSearchParams<{ title?: string; kind?: string }>();
  const [initial] = useState<Draft>(() => ({
    kind: params.kind && KINDS.includes(params.kind) ? (params.kind as TodoKind) : null,
    title: params.title ?? '',
    date: todayIn(),
    time: null,
    timeHint: null,
    repeat: null,
  }));
  return (
    <>
      <Stack.Screen options={{ title: '할 일 추가' }} />
      <Screen>
        <TodoWizard mode="add" initial={initial} save={(fields, requestId) => createTodo(userId, fields, requestId)} />
      </Screen>
    </>
  );
}
