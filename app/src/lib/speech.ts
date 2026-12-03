/**
 * 시각·날짜를 화면에 쓰는 말. 화면 글자와 AI가 소리 내어 읽는 말이 같아야 해서
 * A의 `server/companion/todos/speech.py` 규칙을 그대로 옮겼습니다 (#77 "시각 읽는 법").
 * 숫자 시각("15:30")이나 24시 표기는 쓰지 않습니다.
 */
import type { TimeHint, Todo } from '@/api/b';

export const HINT_NAME: Record<TimeHint, string> = {
  morning: '아침',
  noon: '점심',
  evening: '저녁',
  bedtime: '주무시기 전',
};

const WEEKDAY_NAME: Record<string, string> = {
  MON: '월',
  TUE: '화',
  WED: '수',
  THU: '목',
  FRI: '금',
  SAT: '토',
  SUN: '일',
};

/** 0:00 밤 12시, 5:30 새벽 5시 반, 8:00 오전 8시, 12:00 낮 12시, 21:05 오후 9시 5분 */
export function timePhrase(hour: number, minute: number): string {
  let head: string;
  if (hour === 0) head = '밤 12시';
  else if (hour <= 5) head = `새벽 ${hour}시`;
  else if (hour < 12) head = `오전 ${hour}시`;
  else if (hour === 12) head = '낮 12시';
  else head = `오후 ${hour - 12}시`;
  if (minute === 0) return head;
  if (minute === 30) return `${head} 반`;
  return `${head} ${minute}분`;
}

/**
 * ISO 시각("2026-12-03T15:30:00+09:00")에서 벽시계 시각만 읽음.
 * B는 사용자 시간대로 시각을 주므로 기기 시간대로 바꾸지 않습니다 (해외에 있는 보호자 폰에서도 어르신 시각 그대로).
 */
export function wallClock(iso: string): { date: string; hour: number; minute: number } | null {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})/.exec(iso);
  if (!m) return null;
  return { date: m[1], hour: Number(m[2]), minute: Number(m[3]) };
}

/** 할 일 시각 칸: "오후 3시 반" / 때로 등록한 것은 "아침 (오전 8시)" / 시각 미정은 null */
export function todoTimeLabel(todo: Pick<Todo, 'at' | 'timeHint'>): string | null {
  const clock = todo.at ? wallClock(todo.at) : null;
  const time = clock ? timePhrase(clock.hour, clock.minute) : null;
  if (todo.timeHint) return time ? `${HINT_NAME[todo.timeHint]} (${time})` : HINT_NAME[todo.timeHint];
  return time;
}

/** "매일" / "매주 월·목요일" / 반복 아님은 null */
export function repeatLabel(repeat: Todo['repeat']): string | null {
  if (!repeat) return null;
  if (repeat.freq === 'daily') return '매일';
  const days = (repeat.weekdays ?? []).map((d) => WEEKDAY_NAME[d] ?? d);
  return `매주 ${days.join('·')}요일`;
}

/**
 * "어제" / "오늘" / "내일" / "모레" / "12월 6일 (일)". today는 "YYYY-MM-DD" (사용자 시간대 기준 오늘).
 * 해가 다르면 연도를 붙임: "2027년 12월 6일 (월)" (A `date_phrase`도 연도를 붙임)
 */
export function dateLabel(date: string, today: string): string {
  const day = (s: string) => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)) / 86_400_000;
  const diff = day(date) - day(today);
  if (diff === -1) return '어제';
  if (diff === 0) return '오늘';
  if (diff === 1) return '내일';
  if (diff === 2) return '모레';
  const d = new Date(day(date) * 86_400_000);
  const weekday = '일월화수목금토'[d.getUTCDay()];
  const year = date.slice(0, 4) === today.slice(0, 4) ? '' : `${d.getUTCFullYear()}년 `;
  return `${year}${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 (${weekday})`;
}

/** 지금 한국 시각 기준 오늘 날짜. 사용자 시간대(명세 7 `timezone`)는 로그인 뒤 받아서 씀 */
export function todayIn(timeZone = 'Asia/Seoul', now = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now);
}

/** 다음 날 0시(사용자 시간대, 지금은 한국 고정)까지 남은 시간. 1초 여유를 둠 */
export function msUntilNextDay(now = Date.now()): number {
  const today = todayIn('Asia/Seoul', new Date(now));
  const next = Date.parse(`${today}T00:00:00+09:00`) + 24 * 60 * 60 * 1000;
  return next - now + 1000;
}

/** 화면과 푸시에서 어르신을 부르는 말 (#76 "어르신 호칭"). 실명은 로그인(#40) 뒤에 받음 */
export function seniorName(displayName: string | null): string {
  return displayName ?? '어르신';
}
