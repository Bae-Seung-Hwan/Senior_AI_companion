/**
 * 말로 등록 확인 카드(T5, 구성안 `docs/screens/senior-todos.md` T5)의 글자.
 * 카드의 글은 A가 소리로 한 말과 같은 내용이고, 날짜는 A가 읽은 그대로("내일")에 실제 날짜를 괄호로 더합니다.
 */
import type { TodoAnswer, TodoCard, TodoResult } from '@/api/companion';
import { timePhrase, wallClock } from '@/lib/speech';
import { nowWallClock } from '@/lib/todoDone';

/** 버튼 글자. 누르면 A에는 이 말을 한 것과 같이 넘어감 (A `todos/flow.py` BUTTON_SAID와 같은 말) */
export const TODO_ANSWER_LABEL: Record<TodoAnswer, string> = {
  yes: '네',
  no: '아니요',
  morning: '아침',
  noon: '점심',
  evening: '저녁',
  bedtime: '주무시기 전',
  unknown: '몰라요',
};

/** 단계마다 보여 줄 버튼 (A가 그 단계에서 받는 버튼과 같음) */
export const STAGE_ANSWERS: Record<TodoCard['stage'], TodoAnswer[]> = {
  confirm: ['yes', 'no'],
  ask_time: ['morning', 'noon', 'evening', 'bedtime', 'unknown'],
};

export const STAGE_QUESTION: Record<TodoCard['stage'], string> = {
  confirm: '등록해 드릴까요?',
  ask_time: '몇 시로 알려 드릴까요?',
};

const WEEKDAY = '일월화수목금토';
const NEAR_DAYS = ['오늘', '내일', '모레'];

/** "내일 (11월 29일 일요일)". A가 이미 "12월 3일 목요일"처럼 읽었으면 그대로. 날짜가 없으면(반복) null */
export function cardDateLine(card: Pick<TodoCard, 'date' | 'datePhrase'>): string | null {
  if (!card.date || !card.datePhrase) return null;
  if (!NEAR_DAYS.includes(card.datePhrase)) return card.datePhrase;
  const [y, m, d] = card.date.split('-').map(Number);
  const weekday = WEEKDAY[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${card.datePhrase} (${m}월 ${d}일 ${weekday}요일)`;
}

/** 카드에 줄마다 크게 쓸 것: 날짜(또는 되풀이) → 시각 → 제목 */
export function cardLines(card: TodoCard): string[] {
  return [card.repeatPhrase ?? cardDateLine(card), card.timePhrase, card.title].filter((l): l is string => !!l);
}

export type CardOutcome = {
  /** "✔ 등록해 두었어요" / "이미 등록돼 있어요" / "등록하지 않음" */
  head: string;
  /** 알림 시각 등 한 줄 더. 없으면 null */
  detail: string | null;
  /** 오늘 할 일(T1) 또는 그 할 일(T2)로 가는 링크 */
  link: { label: string; todoId: string | null } | null;
};

/**
 * 지나간 카드에 남길 결과 한 줄 (버튼은 없앰). 실패(`failed`)는 null: A가 "다시 말씀해 주세요"라고 했고
 * 카드는 닫음 (구성안 T5 표)
 */
export function cardOutcome(card: TodoCard, result: TodoResult, today: string): CardOutcome | null {
  switch (result.result) {
    case 'registered': {
      let nextAt = result.nextAt;
      if (nextAt && /(?:Z|[+-]\d{2}:?\d{2})$/i.test(nextAt)) {
        const instant = new Date(nextAt);
        nextAt = Number.isNaN(instant.getTime()) ? null : nowWallClock('Asia/Seoul', instant);
      }
      const at = nextAt ? wallClock(nextAt) : null;
      let detail: string;
      if (!at) detail = '알림 없음';
      else if (!result.reminder) detail = '알림은 아직 준비 중이에요';
      else detail = `${timePhrase(at.hour, at.minute)}에 알려 드려요`;
      // 오늘 할 일에 바로 보이는 것(오늘 날짜, 매일)만 "오늘 할 일 보기"(T1). 내일 이후·매주(오늘이 그 요일인지 모름)는
      // 오늘 할 일에 없을 수 있어서 그 할 일(T2)을 바로 엶
      const shownToday = card.repeatPhrase ? card.repeatPhrase === '매일' : card.date === today;
      if (shownToday) return { head: '✔ 등록해 두었어요', detail, link: { label: '오늘 할 일 보기', todoId: null } };
      const link = result.todoId ? { label: '할 일 보기', todoId: result.todoId } : null;
      return { head: '✔ 등록해 두었어요', detail, link };
    }
    case 'already':
      return {
        head: '이미 등록돼 있어요',
        detail: null,
        link: result.existingTodoId ? { label: '보기', todoId: result.existingTodoId } : null,
      };
    case 'declined':
    case 'not_registered':
      return { head: '등록하지 않음', detail: null, link: null };
    default:
      return null;
  }
}
