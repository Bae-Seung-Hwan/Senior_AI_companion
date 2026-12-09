/**
 * T2~T4 화면의 말 (#46, 구성안 `docs/screens/senior-todos.md` T2·T3·T4).
 * 순수 함수만 둬서 테스트에서 바로 씁니다. 시각을 읽는 법은 `speech.ts`(A `speech.py`와 같음)를 그대로 씁니다.
 */
import type { TimeHint, TodoDetail, TodoFields, TodoKind } from '@/api/b';
import { dateLabel, HINT_NAME, repeatLabel, timePhrase, wallClock } from '@/lib/speech';

const WEEKDAY_LONG = ['일요일', '월요일', '화요일', '수요일', '목요일', '금요일', '토요일'];

/** "YYYY-MM-DD"를 하루 단위 수로 */
function dayNumber(s: string): number {
  return Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)) / 86_400_000;
}

/** today에서 n일 뒤 "YYYY-MM-DD" */
export function addDays(date: string, n: number): string {
  return new Date((dayNumber(date) + n) * 86_400_000).toISOString().slice(0, 10);
}

/** T2 날짜 줄: "11월 29일 일요일 (내일)" / 가까운 날이 아니면 "12월 10일 목요일". 해가 다르면 연도를 붙임 */
export function fullDateLabel(date: string, today: string): string {
  const d = new Date(dayNumber(date) * 86_400_000);
  const year = date.slice(0, 4) === today.slice(0, 4) ? '' : `${d.getUTCFullYear()}년 `;
  const main = `${year}${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${WEEKDAY_LONG[d.getUTCDay()]}`;
  const near = dateLabel(date, today);
  return near.includes('월') ? main : `${main} (${near})`;
}

/** "HH:MM" → "오후 3시 반" */
export function clockPhrase(clock: string): string {
  return timePhrase(Number(clock.slice(0, 2)), Number(clock.slice(3, 5)));
}

/**
 * 시각 칸. 때로 정한 것은 때 이름이 앞: "아침 (오전 8시)" (#77 T1 규칙, T2도 같음).
 * clock은 B가 때를 바꾼 시각 (모르면 때 이름만). 시각 미정은 null
 */
export function timeLabel(t: { time: string | null; timeHint: TimeHint | null; clock?: string | null }): string | null {
  const clock = t.clock ?? t.time;
  if (t.timeHint) return clock ? `${HINT_NAME[t.timeHint]} (${clockPhrase(clock)})` : HINT_NAME[t.timeHint];
  return clock ? clockPhrase(clock) : null;
}

/**
 * T2 위쪽 줄들. 한 번짜리는 [날짜, 시각], 반복은 ["매일 아침 (오전 8시)"] / ["매주 월·목요일 · 오전 9시"]
 * (구성안 "반복 표시" 표). 시각 미정이면 시각 줄을 빼고 알림 줄이 대신 말함
 */
export function scheduleLines(
  d: Pick<TodoDetail, 'date' | 'time' | 'timeHint' | 'clock' | 'repeat'>,
  today: string,
): string[] {
  const time = timeLabel(d);
  const repeat = repeatLabel(d.repeat);
  if (!repeat) return [fullDateLabel(d.date, today), ...(time ? [time] : [])];
  if (!time) return [repeat];
  return [d.timeHint ? `${repeat} ${time}` : `${repeat} · ${time}`];
}

export const NO_ALERT = '시간을 정하지 않아서 알림이 없어요';
/** B가 폰으로 실제 알림을 보내지 못할 때 (`reminder: false`). 오지 않을 알림을 기다리지 않게 (#96 A 리뷰) */
export const ALERT_NOT_READY = '알림은 아직 준비 중이라 소리로 알려 드리지 못해요';

/**
 * 알림 줄 (T2, T3 "다 된 뒤"): "알림: 오후 3시 반에 소리로 알려 드려요".
 * 다음 알림이 오늘이 아니면 날을 붙임 ("알림: 내일 오전 8시에 …"). 지난 한 번짜리는 알림이 끝났다고 말함.
 * reminder(B가 폰으로 실제 보내는지)가 false면 약속하지 않고 ALERT_NOT_READY
 */
export function alertLine(hasTime: boolean, nextAt: string | null, reminder: boolean, today: string): string {
  if (!hasTime) return NO_ALERT;
  const next = nextAt ? wallClock(nextAt) : null;
  if (!next) return '알림 시각이 지났어요';
  if (!reminder) return ALERT_NOT_READY;
  const day = next.date === today ? '' : `${dateLabel(next.date, today)} `;
  return `알림: ${day}${timePhrase(next.hour, next.minute)}에 소리로 알려 드려요`;
}

const DONE_PAST: Record<TodoKind, string> = {
  medication: '드셨어요',
  appointment: '다녀오셨어요',
  task: '하셨어요',
};

const NOT_YET: Record<TodoKind, string> = {
  medication: '아직 안 먹었어요',
  appointment: '아직 안 다녀왔어요',
  task: '아직 안 했어요',
};

/** "오늘은 오전 8시 5분에 드셨어요" */
export function todayDoneLine(kind: TodoKind, completedAt: string): string {
  const c = wallClock(completedAt);
  return c ? `오늘은 ${timePhrase(c.hour, c.minute)}에 ${DONE_PAST[kind]}` : `오늘은 ${DONE_PAST[kind]}`;
}

/** 되돌리기 버튼: "아직 안 먹었어요 (되돌리기)" */
export function undoLabel(kind: TodoKind): string {
  return `${NOT_YET[kind]} (되돌리기)`;
}

export type WeekMark = '✔' | '·' | '';

/**
 * 이번 주 칸 (월~일). 끝낸 날 ✔, 할 날인데 지나도록 안 끝낸 날 ·, 할 날이 아니거나 아직 안 온 날은 빈칸.
 * 오늘은 끝냈을 때만 ✔ (아직 하루가 남아서 점을 찍지 않음). ✗나 빨간색은 쓰지 않음 (#77 A 3차 리뷰)
 */
export function weekMarks(week: { date: string; occurs: boolean; completed: boolean }[], today: string): WeekMark[] {
  return week.map((w) => {
    if (w.completed) return '✔';
    if (w.occurs && w.date < today) return '·';
    return '';
  });
}

export const WEEK_HEAD = ['월', '화', '수', '목', '금', '토', '일'];

/** 마지막 글자에 받침이 있으면 with, 없으면 without (한글이 아니면 받침 없는 쪽) */
export function josa(word: string, withFinal: string, withoutFinal: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  if (code < 0 || code > 11171) return withoutFinal;
  return code % 28 === 0 ? withoutFinal : withFinal;
}

/**
 * 할 일을 한 줄로 (A `describe`와 같은 순서): "내일 오후 3시 반 치과 예약" / "매일 아침 혈압약" / "매주 월·목요일 오전 9시 수영".
 * 때로 정한 것은 때 이름만 (소리로 읽는 말과 같게). 반복이 오늘보다 뒤에 시작하면 "모레부터 매일 …"
 */
export function describe(
  f: Pick<TodoFields, 'title' | 'date' | 'time' | 'timeHint' | 'repeat'>,
  today: string,
): string {
  const time = f.timeHint ? HINT_NAME[f.timeHint] : f.time ? clockPhrase(f.time) : null;
  const repeat = repeatLabel(f.repeat);
  const day = repeat
    ? `${f.date > today ? `${dateLabel(f.date, today)}부터 ` : ''}${repeat}`
    : dateLabel(f.date, today);
  return [day, time, f.title].filter(Boolean).join(' ');
}

/**
 * 등록·고친 뒤 들려줄 말 (A `registered`와 같음). 알림 시각은 때로 정했을 때만 붙임 (B가 바꾼 실제 시각을 알려 드리려고).
 * 시각 미정이면 "시간을 몰라서 알림은 따로 드리지 않을게요."
 * reminder가 false면(B가 폰으로 못 보냄) "알려 드릴게요" 대신 알림이 아직 준비 중이라고 말함 (A도 reminder를 보고 같은 판단)
 */
export function savedSpoken(
  f: Pick<TodoFields, 'title' | 'date' | 'time' | 'timeHint' | 'repeat'>,
  nextAt: string | null,
  reminder: boolean,
  today: string,
  verb = '등록해 두었어요',
): string {
  const head = `${describe(f, today)}, ${verb}.`;
  if (!f.time && !f.timeHint) return `${head} 시간을 몰라서 알림은 따로 드리지 않을게요.`;
  if (!reminder) return `${head} ${ALERT_NOT_READY}.`;
  const next = f.timeHint && nextAt ? wallClock(nextAt) : null;
  return next ? `${head} ${timePhrase(next.hour, next.minute)}에 알려 드릴게요.` : head;
}

/** T4 질문. 한 번짜리 ["치과 예약을 지울까요?", "내일 오후 3시 반"], 반복 ["앞으로 다 지울까요?", "(혈압약, 매일 아침)"] */
export function deleteQuestion(
  d: Pick<TodoDetail, 'title' | 'date' | 'time' | 'timeHint' | 'clock' | 'repeat'>,
  today: string,
): [string, string] {
  if (d.repeat) {
    const when = [repeatLabel(d.repeat), d.timeHint ? HINT_NAME[d.timeHint] : d.clock ? clockPhrase(d.clock) : null]
      .filter(Boolean)
      .join(' ');
    return ['앞으로 다 지울까요?', `(${d.title}, ${when})`];
  }
  const time = d.timeHint ? HINT_NAME[d.timeHint] : d.clock ? clockPhrase(d.clock) : null;
  return [
    `${d.title}${josa(d.title, '을', '를')} 지울까요?`,
    [dateLabel(d.date, today), time].filter(Boolean).join(' '),
  ];
}

/** "치과 예약은 이미 등록돼 있어요" (A `already_registered`와 같음) */
export function duplicateLine(title: string): string {
  return `${title}${josa(title, '은', '는')} 이미 등록돼 있어요`;
}

export const PAST_DATE = '이미 지난 날짜나 시각이에요. 다시 골라 주세요';
export const SAVE_FAILED = '지금은 적지 못했어요. 다시 눌러 주세요.';
/**
 * B `409 REPEAT_ENDED`: 이미 끝난 반복(종료일이 지남)의 날짜·시각·되풀이를 바꾸려 함. 다시 눌러도 같아서
 * "다시 눌러 주세요" 대신 새로 넣게 안내 (이름·종류는 고칠 수 있음, #96 A 리뷰)
 */
export const REPEAT_ENDED = '이미 끝난 되풀이라 날짜·시각·되풀이는 바꿀 수 없어요. 새로 추가해 주세요';
/** REPEAT_ENDED 뒤 확인 카드의 날짜·시각·되풀이를 처음 값으로 되돌렸다는 안내 */
export const SCHEDULE_RESTORED = '일정은 처음대로 두었어요';
export const NOTHING_CHANGED = '바뀐 것이 없어요';

/** 바뀐 칸만. time·time_hint는 B에서 한 묶음이라 둘 중 하나라도 바뀌면 둘 다 */
export function changedFields(before: TodoFields, after: TodoFields): Partial<TodoFields> {
  const out: Partial<TodoFields> = {};
  if (after.kind !== before.kind) out.kind = after.kind;
  if (after.title !== before.title) out.title = after.title;
  if (after.date !== before.date) out.date = after.date;
  if (after.time !== before.time || after.timeHint !== before.timeHint) {
    out.time = after.time;
    out.timeHint = after.timeHint;
  }
  if (repeatKey(after.repeat) !== repeatKey(before.repeat)) out.repeat = after.repeat;
  return out;
}

/** 반복을 비교할 값. B는 매일에도 `weekdays: null`을 주므로 없는 것과 같게 봄 */
function repeatKey(r: TodoFields['repeat']): string {
  if (!r) return 'once';
  return r.freq === 'daily' ? 'daily' : `weekly:${[...(r.weekdays ?? [])].sort().join(',')}`;
}
