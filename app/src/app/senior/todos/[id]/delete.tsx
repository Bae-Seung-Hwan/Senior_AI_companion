import { router, Stack, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';
import { AccessibilityInfo } from 'react-native';

import { deleteTodo, fetchTodoDetail, type TodoDetail } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { firstParam } from '@/lib/params';
import { todayIn } from '@/lib/speech';
import { deleteQuestion } from '@/lib/todoText';
import { useLoad } from '@/lib/useLoad';

const DELETE_FAILED = '지금은 지우지 못했어요. 다시 눌러 주세요.';

/**
 * T4 지우기 확인 (#46, 구성안 T4). 버튼은 "확인/취소" 대신 일어나는 일 그대로 ("네, 지울게요" / "아니요, 둘게요").
 * 지우면 "치과 예약, 지웠어요." 소리와 함께 T1로 돌아갑니다 (상세 화면도 닫음: 지운 할 일이 뒤에 남지 않게).
 */
export default function TodoDeleteScreen() {
  const id = firstParam(useLocalSearchParams<{ id: string | string[] }>().id);
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchTodoDetail(userId, id), [userId, id]);
  const [state, reload] = useLoad(load);

  return (
    <>
      <Stack.Screen options={{ title: '지우기' }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' &&
          (state.data ? (
            <Confirm todo={state.data} userId={userId} />
          ) : (
            <>
              <Txt variant="large">이 할 일은 이미 지워졌어요.</Txt>
              <BigButton label="오늘 할 일로" onPress={() => router.dismissTo('/senior/todos')} />
            </>
          ))}
      </Screen>
    </>
  );
}

function Confirm({ todo, userId }: { todo: TodoDetail; userId: string }) {
  const [question, sub] = deleteQuestion(todo, todayIn());
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const remove = async () => {
    setBusy(true);
    setFailed(false);
    try {
      await deleteTodo(userId, todo.todoId);
      AccessibilityInfo.announceForAccessibility(`${todo.title}, 지웠어요.`);
      router.dismissTo('/senior/todos');
    } catch {
      setFailed(true);
      setBusy(false);
      AccessibilityInfo.announceForAccessibility(DELETE_FAILED);
    }
  };

  return (
    <>
      <Txt variant="title">{question}</Txt>
      <Txt variant="large">{sub}</Txt>
      <BigButton label="네, 지울게요" disabled={busy} onPress={() => void remove()} />
      <BigButton label="아니요, 둘게요" disabled={busy} onPress={() => router.back()} />
      {failed && <Txt>{DELETE_FAILED}</Txt>}
    </>
  );
}
