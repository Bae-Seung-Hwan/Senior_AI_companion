import { useCallback } from 'react';
import { View } from 'react-native';

import { fetchTodos, type Todo } from '@/api/b';
import { Api } from '@/api/config';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { dateLabel, repeatLabel, todayIn, todoTimeLabel } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

/**
 * T1 오늘 할 일 (#46, 구성안 `docs/screens/senior-todos.md`).
 * 뼈대: 목록만. 끝냄 버튼("먹었어요"), 읽어 주기, 말로 추가하기(A #19)는 B 앱 API가 생기면 붙입니다.
 */
export default function SeniorTodos() {
  const load = useCallback(() => fetchTodos(Api.demoSeniorId), []);
  const [state, reload] = useLoad(load);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;

  // 글자가 아니라 시각 값으로 정렬 (시간대 표기가 섞여도 순서가 맞게)
  const timed = state.data.filter((t) => t.nextAt).sort((a, b) => Date.parse(a.nextAt!) - Date.parse(b.nextAt!));
  const untimed = state.data.filter((t) => !t.nextAt);
  const today = todayIn();

  if (state.data.length === 0) {
    return (
      <Screen>
        <Txt variant="large">오늘은 정해 둔 일이 없어요</Txt>
      </Screen>
    );
  }

  return (
    <Screen>
      {timed.map((t) => (
        <TodoRow key={t.todoId} todo={t} today={today} />
      ))}
      {untimed.length > 0 && (
        <View style={{ gap: 16, marginTop: 8 }}>
          <Txt variant="large">시간 안 정한 일</Txt>
          {untimed.map((t) => (
            <TodoRow key={t.todoId} todo={t} today={today} />
          ))}
        </View>
      )}
    </Screen>
  );
}

function TodoRow({ todo, today }: { todo: Todo; today: string }) {
  const time = todoTimeLabel(todo);
  const repeat = repeatLabel(todo.repeat);
  const day = todo.nextAt && !todo.repeat ? dateLabel(todo.nextAt.slice(0, 10), today) : null;
  const when = [repeat ?? day, time].filter(Boolean).join(' ');
  return (
    <Card>
      <Txt variant="secondary">{when || '알림 없음'}</Txt>
      <Txt variant="large">{todo.title}</Txt>
    </Card>
  );
}
