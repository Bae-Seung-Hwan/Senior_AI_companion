import { Stack } from 'expo-router';
import { useState } from 'react';

import { createTodo } from '@/api/b';
import { Api } from '@/api/config';
import { Screen } from '@/components/Screen';
import { type Draft, TodoWizard } from '@/components/TodoWizard';
import { todayIn } from '@/lib/speech';

/** T3 손으로 추가하기 (#46, 구성안 T3). B `POST /senior/todos` (`source_type: "manual"`) */
export default function NewTodoScreen() {
  const userId = Api.demoSeniorId;
  const [initial] = useState<Draft>(() => ({
    kind: null,
    title: '',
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
