/**
 * 할 일 끝냄 버튼의 말 (#77 T1 표). 쉬운 말: "완료" 대신 먹었어요·다녀왔어요·했어요.
 */
import type { Todo, TodoKind } from '@/api/b';
import { repeatLabel, timePhrase, todoTimeLabel, wallClock } from '@/lib/speech';

/** 끝냄 버튼 글자 */
export const DONE_WORD: Record<TodoKind, string> = {
  medication: '먹었어요',
  appointment: '다녀왔어요',
  task: '했어요',
};

const DONE_SPOKEN: Record<TodoKind, string> = {
  medication: '드신',
  appointment: '다녀오신',
  task: '하신',
};

/** 기록하지 못했을 때 그 줄 아래에 쓰는 말 */
export const DONE_FAILED = '지금은 적지 못했어요. 다시 눌러 주세요.';

/** 끝낸 뒤 버튼 자리에 쓰는 말. 약만 끝낸 시각을 붙임: "✔ 먹었어요 · 오전 8시 5분" / "✔ 다녀왔어요" */
export function doneLabel(kind: TodoKind, completedAt: string): string {
  const word = `✔ ${DONE_WORD[kind]}`;
  if (kind !== 'medication') return word;
  const clock = wallClock(completedAt);
  return clock ? `${word} · ${timePhrase(clock.hour, clock.minute)}` : word;
}

/** 끝낸 뒤 들려줄 말 (#77 T1 "누른 뒤 소리"): "혈압약, 드신 걸로 적어 둘게요." */
export function doneSpoken(todo: Pick<Todo, 'kind' | 'title'>): string {
  return `${todo.title}, ${DONE_SPOKEN[todo.kind]} 걸로 적어 둘게요.`;
}

/** 회차 하나를 가리키는 키. 반복 할 일은 날마다 따로 끝내므로 날짜까지 */
export function todoKey(todo: Pick<Todo, 'todoId' | 'occurrenceDate'>): string {
  return `${todo.todoId}@${todo.occurrenceDate}`;
}

/**
 * 누르자마자 보여 줄 끝낸 시각 ("YYYY-MM-DDTHH:MM:SS", 시간대 없음). 서버 답이 오면 서버 값으로 바뀝니다.
 * 기기 시간대가 아니라 사용자 시간대 벽시계로 (명세 7 `timezone`은 로그인 뒤 받음).
 */
export function nowWallClock(timeZone = 'Asia/Seoul', now = new Date()): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hourCycle: 'h23',
    })
      .formatToParts(now)
      .map((p) => [p.type, p.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}`;
}

/** 명세 공통 규칙의 request_id (UUID). 같은 누름을 다시 보낼 때만 같은 값을 씀 */
export function newRequestId(): string {
  const c = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto;
  if (c?.randomUUID) return c.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (ch) => {
    const r = Math.floor(Math.random() * 16);
    return (ch === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

/**
 * 줄 위의 작은 글씨: "매일 아침 (오전 8시)" / "오후 3시 반" / 반복인데 시각이 없으면 "매일"만 /
 * 반복도 시각도 없으면 "알림 없음". "매일 알림 없음"처럼 읽히지 않게 (#85 A 리뷰)
 */
export function whenLabel(todo: Pick<Todo, 'repeat' | 'at' | 'timeHint'>): string {
  const repeat = repeatLabel(todo.repeat);
  const time = todoTimeLabel(todo);
  if (time) return [repeat, time].filter(Boolean).join(' ');
  return repeat ?? '알림 없음';
}
