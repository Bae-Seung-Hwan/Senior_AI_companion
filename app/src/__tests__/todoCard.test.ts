import type { TodoCard, TodoResult } from '@/api/companion';
import { cardDateLine, cardLines, cardOutcome } from '@/lib/todoCard';

const card: TodoCard = {
  cardId: 'tc_1',
  stage: 'confirm',
  title: '치과 예약',
  date: '2026-11-29',
  datePhrase: '내일',
  timePhrase: '오후 3시 반',
  repeatPhrase: null,
  more: false,
};
const result = (over: Partial<TodoResult>): TodoResult => ({
  cardId: 'tc_1',
  result: 'registered',
  todoId: 't_1',
  nextAt: null,
  reminder: false,
  existingTodoId: null,
  ...over,
});

it('날짜: 오늘·내일·모레는 실제 날짜를 괄호로, 먼 날은 A가 읽은 그대로, 반복은 되풀이', () => {
  expect(cardDateLine(card)).toBe('내일 (11월 29일 일요일)');
  expect(cardDateLine({ date: '2026-12-03', datePhrase: '12월 3일 목요일' })).toBe('12월 3일 목요일');
  expect(cardDateLine({ date: null, datePhrase: null })).toBeNull();
  expect(cardLines({ ...card, date: null, datePhrase: null, repeatPhrase: '매일', timePhrase: '아침' })).toEqual([
    '매일',
    '아침',
    '치과 예약',
  ]);
  expect(cardLines({ ...card, timePhrase: null })).toEqual(['내일 (11월 29일 일요일)', '치과 예약']);
});

it('결과 한 줄: 알림 시각·알림 없음·준비 중, 이미 있음은 그 할 일로, 실패는 남기지 않음', () => {
  const at = '2026-11-29T15:30:00+09:00';
  expect(cardOutcome(card, result({ nextAt: at, reminder: true }), '2026-11-28')).toEqual({
    head: '✔ 등록해 두었어요',
    detail: '오후 3시 반에 알려 드려요',
    link: { label: '할 일 보기 ›', todoId: 't_1' }, // 내일 할 일은 오늘 할 일에 없어서 그 할 일로
  });
  expect(cardOutcome(card, result({ nextAt: at }), '2026-11-29')?.detail).toBe('알림은 아직 준비 중이에요');
  expect(cardOutcome(card, result({}), '2026-11-29')).toMatchObject({
    detail: '알림 없음',
    link: { label: '오늘 할 일 보기 ›' },
  });
  const repeating = (repeatPhrase: string) => ({ ...card, date: null, datePhrase: null, repeatPhrase });
  expect(cardOutcome(repeating('매일'), result({}), '2026-11-28')?.link?.label).toBe('오늘 할 일 보기 ›');
  expect(cardOutcome(repeating('매주 월요일'), result({}), '2026-11-28')?.link).toEqual({
    label: '할 일 보기 ›',
    todoId: 't_1',
  });
  expect(cardOutcome(card, result({ todoId: null }), '2026-11-28')?.link).toBeNull(); // 열 할 일을 모르면 링크 없음
  expect(cardOutcome(card, result({ result: 'already', existingTodoId: 't_7' }), '2026-11-28')).toEqual({
    head: '이미 등록돼 있어요',
    detail: null,
    link: { label: '보기 ›', todoId: 't_7' },
  });
  expect(cardOutcome(card, result({ result: 'not_registered' }), '2026-11-28')?.head).toBe('등록하지 않음');
  expect(cardOutcome(card, result({ result: 'failed' }), '2026-11-28')).toBeNull();
});
