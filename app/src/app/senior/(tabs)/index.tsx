import { router } from 'expo-router';
import { useCallback, useEffect } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { fetchMyName, fetchTodos, type Todo } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { Icon } from '@/components/Icon';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { Colors, FontSize, Radius, Spacing } from '@/constants/theme';
import { msUntilNextDay, repeatLabel, seniorName, timePhrase, todayIn, wallClock } from '@/lib/speech';
import { DONE_FAILED, DONE_WORD, nowWallClock } from '@/lib/todoDone';
import { useLoad } from '@/lib/useLoad';
import { useTodoDone } from '@/lib/useTodoDone';

const NO_TODOS: Todo[] = [];

/** 호칭은 없어도 "어르신"으로 부르면 되어서, 할 일만 꼭 받음 */
async function loadHome(userId: string) {
  const [name, todos] = await Promise.allSettled([fetchMyName(userId), fetchTodos(userId)]);
  if (todos.status === 'rejected') throw todos.reason;
  return { name: name.status === 'fulfilled' ? name.value : null, todos: todos.value };
}

/** "좋은 아침이에요" / "좋은 오후예요" / "편안한 저녁이에요" (지금 한국 시각) */
export function greeting(clock: string): string {
  const hour = Number(clock.slice(11, 13));
  if (hour < 12) return '좋은 아침이에요';
  if (hour < 18) return '좋은 오후예요';
  return '편안한 저녁이에요';
}

/** "12월 18일 금요일" */
export function todayTitle(date: string): string {
  const d = new Date(`${date}T00:00:00Z`);
  return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${'일월화수목금토'[d.getUTCDay()]}요일`;
}

const clockOf = (iso: string | null) => {
  const c = iso ? wallClock(iso) : null;
  return c ? timePhrase(c.hour, c.minute) : null;
};

/**
 * 어르신 홈 (디자인 방향 D). 인사 + 오늘 다음 할 일 하나(바로 끝냄 버튼) + 오늘 끝낸 일.
 * 전체 목록은 "할 일" 탭(T1). 다음 할 일은 오늘 회차 중 안 끝낸 것을 시각 순으로 맨 앞 (시각 없는 일은 뒤로).
 */
export default function SeniorHome() {
  const userId = Api.demoSeniorId;
  const load = useCallback(() => loadHome(userId), [userId]);
  const [state, reload] = useLoad(load);
  const todos = state.status === 'ok' ? state.data.todos : NO_TODOS;
  const done = useTodoDone(userId, todos, { onSaved: reload });

  // 켜 둔 채 자정이 지나면 새 날의 할 일로 (T1과 같음)
  useEffect(() => {
    const timer = setTimeout(reload, msUntilNextDay());
    return () => clearTimeout(timer);
  }, [reload, state]);

  if (state.status === 'loading') return <Screen top><Loading /></Screen>;
  if (state.status === 'error') return <Screen top><LoadFailed onRetry={reload} /></Screen>;

  const today = todayIn();
  const byTime = (a: Todo, b: Todo) => (a.at ? Date.parse(a.at) : Infinity) - (b.at ? Date.parse(b.at) : Infinity);
  const todays = todos.filter((t) => t.occurrenceDate === today).sort(byTime);
  const next = todays.find((t) => !done.completedAt(t));
  const finished = todays.filter((t) => done.completedAt(t));

  return (
    <Screen top>
      <View accessibilityRole="header" style={styles.hello}>
        <Txt variant="title">{`${seniorName(state.data.name)},\n${greeting(nowWallClock())}`}</Txt>
        <Txt variant="secondary">{todayTitle(today)}</Txt>
      </View>

      <Card>
        <Txt variant="secondary">다음 할 일</Txt>
        {next ? (
          <>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${clockOf(next.at) ?? '시간 안 정함'}, ${next.title}`}
              accessibilityHint="자세히 봅니다"
              onPress={() => router.push({ pathname: '/senior/todos/[id]', params: { id: next.todoId } })}
              style={({ pressed }) => [{ gap: Spacing.small }, pressed && { opacity: 0.6 }]}
            >
              {clockOf(next.at) && <Txt variant="number">{clockOf(next.at)}</Txt>}
              <View style={styles.row}>
                <View style={[styles.badge, { backgroundColor: Colors.primarySoft }]}>
                  <Icon name={next.kind === 'medication' ? 'pill' : 'todos'} size={28} color={Colors.primary} />
                </View>
                <View style={styles.grow}>
                  <Txt variant="large">{next.title}</Txt>
                </View>
                {repeatLabel(next.repeat) && (
                  <Text style={styles.chip} maxFontSizeMultiplier={1.6}>{repeatLabel(next.repeat)}</Text>
                )}
              </View>
            </Pressable>
            <BigButton label={DONE_WORD[next.kind]} hint={`${next.title}, 끝낸 걸로 적어요`} onPress={() => void done.press(next)} />
            {done.hasFailed(next) && <Txt>{DONE_FAILED}</Txt>}
          </>
        ) : (
          <Txt variant="large">{todays.length > 0 ? '오늘 할 일을 다 하셨어요' : '오늘은 정해 둔 일이 없어요'}</Txt>
        )}
      </Card>

      {finished.length > 0 && (
        <Card>
          <Txt variant="secondary">오늘 한 일</Txt>
          {finished.map((t) => (
            <View key={`${t.todoId}@${t.occurrenceDate}`} style={styles.row}>
              <View style={[styles.badge, { backgroundColor: Colors.okSoft }]}>
                <Icon name="check" size={28} color={Colors.ok} />
              </View>
              <View style={styles.grow}>
                <Txt variant="large">{t.title}</Txt>
                <Txt variant="ok">{[clockOf(done.completedAt(t)), DONE_WORD[t.kind]].filter(Boolean).join(' · ')}</Txt>
              </View>
            </View>
          ))}
        </Card>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  hello: { gap: Spacing.small, marginBottom: Spacing.small },
  row: { flexDirection: 'row', alignItems: 'center', gap: Spacing.medium },
  grow: { flex: 1 },
  badge: { width: 48, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center' },
  chip: {
    color: Colors.primary,
    backgroundColor: Colors.primarySoft,
    fontSize: FontSize.body,
    fontWeight: '700',
    borderRadius: Radius.chip,
    paddingHorizontal: 14,
    paddingVertical: 4,
    overflow: 'hidden',
  },
});
