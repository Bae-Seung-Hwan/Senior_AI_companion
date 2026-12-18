import { router, Stack, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';
import { AccessibilityInfo, StyleSheet, Text, View } from 'react-native';

import { fetchTodoDetail, type TodoDetail, undoTodoDone } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { Colors, FontSize } from '@/constants/theme';
import { firstParam } from '@/lib/params';
import { dateLabel, todayIn } from '@/lib/speech';
import { alertLine, SAVE_FAILED, scheduleLines, todayDoneLine, undoLabel, WEEK_HEAD, weekMarks } from '@/lib/todoText';
import { useLoad } from '@/lib/useLoad';

/**
 * T2 할 일 상세 (#46, 구성안 `docs/screens/senior-todos.md` T2).
 * 화면이 보일 때마다 다시 받아서, 고치고 돌아오면 고친 내용이 보입니다.
 * 🔊 읽어 주기는 T1과 함께 TTS(#47)를 붙일 때 넣습니다.
 */
export default function TodoDetailScreen() {
  const id = firstParam(useLocalSearchParams<{ id: string | string[] }>().id);
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchTodoDetail(userId, id), [userId, id]);
  const [state, reload] = useLoad(load);

  return (
    <>
      <Stack.Screen options={{ title: '할 일 보기' }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' &&
          (state.data ? (
            <Detail todo={state.data} userId={userId} onChanged={reload} />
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

function Detail({ todo, userId, onChanged }: { todo: TodoDetail; userId: string; onChanged: () => void }) {
  const today = todayIn();
  const hasTime = todo.clock !== null;
  const [undoing, setUndoing] = useState(false);
  const [undoFailed, setUndoFailed] = useState(false);
  const doneAt = todo.today?.completedAt ?? null;

  const undo = async () => {
    if (!todo.today) return;
    setUndoing(true);
    setUndoFailed(false);
    try {
      await undoTodoDone(userId, { todoId: todo.todoId, occurrenceDate: todo.today.occurrenceDate });
      AccessibilityInfo.announceForAccessibility(`${todo.title}, 안 한 걸로 되돌렸어요.`);
      onChanged();
    } catch {
      setUndoFailed(true);
      AccessibilityInfo.announceForAccessibility(SAVE_FAILED);
    } finally {
      setUndoing(false);
    }
  };

  return (
    <>
      <Txt variant="title">{todo.title}</Txt>

      <View style={styles.block}>
        {scheduleLines(todo, today).map((line) => (
          <Txt key={line} variant="large">
            {line}
          </Txt>
        ))}
        <Txt>{alertLine(hasTime, todo.nextAt, todo.reminder, today)}</Txt>
        {!hasTime && (
          <LinkButton
            label="시간 정하기"
            hint="몇 시에 할지 고릅니다"
            onPress={() =>
              router.push({ pathname: '/senior/todos/[id]/edit', params: { id: todo.todoId, step: 'time' } })
            }
          />
        )}
      </View>

      {doneAt && (
        <View style={styles.block}>
          <Txt variant="large">{todayDoneLine(todo.kind, doneAt)}</Txt>
          <BigButton
            label={undoLabel(todo.kind)}
            hint="잘못 누르셨을 때 오늘 기록을 지웁니다"
            disabled={undoing}
            onPress={() => void undo()}
          />
          {undoFailed && <Txt>{SAVE_FAILED}</Txt>}
        </View>
      )}

      {todo.week && <Week week={todo.week} today={today} />}

      {todo.spoken && (
        <Card>
          <Txt variant="secondary">이렇게 말씀하셨어요</Txt>
          <Txt variant="large">“{todo.spoken.originalText}”</Txt>
          <Txt variant="secondary">{saidOnLabel(todo.spoken.saidOn, today)}</Txt>
        </Card>
      )}

      <View style={styles.buttons}>
        <BigButton
          label="고치기"
          hint="날짜나 시각, 이름을 바꿉니다"
          onPress={() => router.push({ pathname: '/senior/todos/[id]/edit', params: { id: todo.todoId } })}
        />
        <BigButton
          label="지우기"
          hint="지울지 한 번 더 물어봅니다"
          onPress={() => router.push({ pathname: '/senior/todos/[id]/delete', params: { id: todo.todoId } })}
        />
      </View>
    </>
  );
}

/** "11월 28일 AI와 이야기하실 때" (가까운 날이면 "어제 AI와 …") */
function saidOnLabel(saidOn: string, today: string): string {
  return `${dateLabel(saidOn.slice(0, 10), today)} AI와 이야기하실 때`;
}

function Week({ week, today }: { week: NonNullable<TodoDetail['week']>; today: string }) {
  const marks = weekMarks(week, today);
  // 화면 읽기 도구는 칸을 하나씩 읽지 않고 한 문장으로: "이번 주, 월요일 했음, 화요일 안 함, …"
  const spoken = marks
    .map((m, i) => (m === '✔' ? `${WEEK_HEAD[i]}요일 했음` : m === '·' ? `${WEEK_HEAD[i]}요일 안 함` : null))
    .filter(Boolean)
    .join(', ');
  return (
    <View style={styles.block}>
      <Txt variant="large">이번 주</Txt>
      <View style={styles.week} accessible accessibilityLabel={`이번 주, ${spoken || '아직 기록 없음'}`}>
        {WEEK_HEAD.map((d, i) => (
          <View key={d} style={styles.day}>
            <Text style={styles.dayHead} maxFontSizeMultiplier={1.6}>
              {d}
            </Text>
            <Text style={styles.dayMark} maxFontSizeMultiplier={1.6}>
              {marks[i] || ' '}
            </Text>
          </View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  block: { gap: 8 },
  buttons: { gap: 16, marginTop: 8 },
  week: { flexDirection: 'row', justifyContent: 'space-between' },
  day: { alignItems: 'center', flex: 1, gap: 4 },
  dayHead: { fontSize: FontSize.body, color: Colors.textSecondary },
  dayMark: { fontSize: FontSize.large, color: Colors.text, fontWeight: '700', minHeight: FontSize.large * 1.4 },
});
