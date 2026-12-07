import type { TodoDetail, TodoFields } from '@/api/b';
import {
  addDays,
  ALERT_NOT_READY,
  alertLine,
  changedFields,
  deleteQuestion,
  describe as describeTodo,
  duplicateLine,
  fullDateLabel,
  josa,
  NO_ALERT,
  savedSpoken,
  scheduleLines,
  timeLabel,
  todayDoneLine,
  undoLabel,
  weekMarks,
} from '@/lib/todoText';

const TODAY = '2026-11-28'; // 토요일

const base: TodoFields = {
  kind: 'appointment',
  title: '치과 예약',
  date: '2026-11-29',
  time: '15:30',
  timeHint: null,
  repeat: null,
};

function detail(over: Partial<TodoDetail>): TodoDetail {
  return {
    ...base,
    todoId: 't_1',
    sourceType: 'voice',
    clock: '15:30',
    nextAt: '2026-11-29T15:30:00+09:00',
    reminder: true,
    today: null,
    week: null,
    spoken: null,
    ...over,
  };
}

it('addDays: 달·해를 넘김', () => {
  expect(addDays('2026-11-30', 1)).toBe('2026-12-01');
  expect(addDays('2026-12-31', 1)).toBe('2027-01-01');
  expect(addDays('2026-12-01', -1)).toBe('2026-11-30');
});

it('fullDateLabel: 가까운 날은 괄호, 해가 다르면 연도 (구성안 T2)', () => {
  expect(fullDateLabel('2026-11-29', TODAY)).toBe('11월 29일 일요일 (내일)');
  expect(fullDateLabel('2026-11-28', TODAY)).toBe('11월 28일 토요일 (오늘)');
  expect(fullDateLabel('2026-12-03', TODAY)).toBe('12월 3일 목요일');
  expect(fullDateLabel('2027-01-04', TODAY)).toBe('2027년 1월 4일 월요일');
});

it('timeLabel: 때 이름이 앞, 시각은 괄호 / 미정은 null', () => {
  expect(timeLabel({ time: null, timeHint: 'morning', clock: '08:00' })).toBe('아침 (오전 8시)');
  expect(timeLabel({ time: null, timeHint: 'bedtime' })).toBe('주무시기 전');
  expect(timeLabel({ time: '15:30', timeHint: null })).toBe('오후 3시 반');
  expect(timeLabel({ time: null, timeHint: null, clock: null })).toBeNull();
});

it('scheduleLines: 구성안 "반복 표시" 표', () => {
  expect(scheduleLines(detail({}), TODAY)).toEqual(['11월 29일 일요일 (내일)', '오후 3시 반']);
  expect(
    scheduleLines(
      detail({ repeat: { freq: 'daily', weekdays: null }, time: null, timeHint: 'morning', clock: '08:00' }),
      TODAY,
    ),
  ).toEqual(['매일 아침 (오전 8시)']);
  expect(
    scheduleLines(
      detail({ repeat: { freq: 'weekly', weekdays: ['MON', 'THU'] }, time: '09:00', clock: '09:00' }),
      TODAY,
    ),
  ).toEqual(['매주 월·목요일 · 오전 9시']);
  // 시각 미정: 시각 줄 없음 (알림 줄이 "시간을 정하지 않아서…")
  expect(scheduleLines(detail({ time: null, clock: null }), TODAY)).toEqual(['11월 29일 일요일 (내일)']);
  expect(scheduleLines(detail({ repeat: { freq: 'daily' }, time: null, clock: null }), TODAY)).toEqual(['매일']);
});

it('alertLine: 다음 알림 / 오늘이 아니면 날 / 시각 미정 / 지난 한 번짜리 / 폰으로 못 보냄', () => {
  expect(alertLine(true, '2026-11-28T15:30:00+09:00', true, TODAY)).toBe('알림: 오후 3시 반에 소리로 알려 드려요');
  expect(alertLine(true, '2026-11-29T08:00:00+09:00', true, TODAY)).toBe(
    '알림: 내일 오전 8시에 소리로 알려 드려요',
  );
  expect(alertLine(false, null, false, TODAY)).toBe(NO_ALERT);
  expect(alertLine(true, null, false, TODAY)).toBe('알림 시각이 지났어요');
  // B가 폰으로 실제 보내지 못하면(reminder: false) 약속하지 않음 (#96 A 리뷰)
  expect(alertLine(true, '2026-11-28T15:30:00+09:00', false, TODAY)).toBe(ALERT_NOT_READY);
});

it('오늘 끝냄 줄과 되돌리기 버튼 (종류별 말)', () => {
  expect(todayDoneLine('medication', '2026-11-28T08:05:00+09:00')).toBe('오늘은 오전 8시 5분에 드셨어요');
  expect(todayDoneLine('task', '2026-11-28T20:00:00')).toBe('오늘은 오후 8시에 하셨어요');
  expect(undoLabel('medication')).toBe('아직 안 먹었어요 (되돌리기)');
  expect(undoLabel('appointment')).toBe('아직 안 다녀왔어요 (되돌리기)');
});

it('weekMarks: 끝낸 날 ✔, 지난 할 날 ·, 할 날 아님·오늘·앞날은 빈칸 (#77 A 3차 리뷰)', () => {
  const days = ['2026-11-23', '2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28', '2026-11-29'];
  const occurs = [true, false, false, true, false, true, true]; // 월·목·토·일
  const completed = [true, false, false, false, false, false, false];
  const week = days.map((date, i) => ({ date, occurs: occurs[i], completed: completed[i] }));
  expect(weekMarks(week, TODAY)).toEqual(['✔', '', '', '·', '', '', '']);
  week[5].completed = true;
  expect(weekMarks(week, TODAY)[5]).toBe('✔');
});

it('josa: 받침에 따라', () => {
  expect(josa('치과 예약', '을', '를')).toBe('을');
  expect(josa('관리비 내기', '을', '를')).toBe('를');
  expect(josa('ABC', '은', '는')).toBe('는');
  expect(duplicateLine('치과 예약')).toBe('치과 예약은 이미 등록돼 있어요');
  expect(duplicateLine('혈압약')).toBe('혈압약은 이미 등록돼 있어요');
  expect(duplicateLine('수영 가기')).toBe('수영 가기는 이미 등록돼 있어요');
});

it('describe: A 확인 질문과 같은 순서 (구성안 T3 ⑤)', () => {
  expect(describeTodo(base, TODAY)).toBe('내일 오후 3시 반 치과 예약');
  expect(
    describeTodo(
      { ...base, title: '혈압약', date: TODAY, time: null, timeHint: 'morning', repeat: { freq: 'daily' } },
      TODAY,
    ),
  ).toBe('매일 아침 혈압약');
  expect(
    describeTodo(
      { ...base, title: '수영', date: TODAY, time: '09:00', repeat: { freq: 'weekly', weekdays: ['MON', 'THU'] } },
      TODAY,
    ),
  ).toBe('매주 월·목요일 오전 9시 수영');
  expect(describeTodo({ ...base, date: '2026-11-30', time: null, repeat: { freq: 'daily' } }, TODAY)).toBe(
    '모레부터 매일 치과 예약',
  );
  expect(describeTodo({ ...base, time: null }, TODAY)).toBe('내일 치과 예약');
});

it('savedSpoken: 때로 정했을 때만 알림 시각, 시각 미정은 알림 없음 (A registered)', () => {
  expect(savedSpoken(base, '2026-11-29T15:30:00+09:00', true, TODAY)).toBe('내일 오후 3시 반 치과 예약, 등록해 두었어요.');
  const pill = {
    ...base,
    title: '혈압약',
    date: TODAY,
    time: null,
    timeHint: 'morning' as const,
    repeat: { freq: 'daily' as const },
  };
  expect(savedSpoken(pill, '2026-11-29T08:00:00+09:00', true, TODAY)).toBe(
    '매일 아침 혈압약, 등록해 두었어요. 오전 8시에 알려 드릴게요.',
  );
  expect(savedSpoken({ ...base, time: null }, null, false, TODAY)).toBe(
    '내일 치과 예약, 등록해 두었어요. 시간을 몰라서 알림은 따로 드리지 않을게요.',
  );
  expect(savedSpoken(base, null, true, TODAY, '고쳐 두었어요')).toBe('내일 오후 3시 반 치과 예약, 고쳐 두었어요.');
  // 폰으로 못 보내면 "알려 드릴게요" 대신 준비 중
  expect(savedSpoken(pill, '2026-11-29T08:00:00+09:00', false, TODAY)).toBe(
    '매일 아침 혈압약, 등록해 두었어요. 알림은 아직 준비 중이라 소리로 알려 드리지 못해요.',
  );
});

it('deleteQuestion: 한 번짜리 / 반복은 "앞으로 다" (구성안 T4)', () => {
  expect(deleteQuestion(detail({}), TODAY)).toEqual(['치과 예약을 지울까요?', '내일 오후 3시 반']);
  expect(
    deleteQuestion(
      detail({ title: '혈압약', repeat: { freq: 'daily' }, time: null, timeHint: 'morning', clock: '08:00' }),
      TODAY,
    ),
  ).toEqual(['앞으로 다 지울까요?', '(혈압약, 매일 아침)']);
});

describe('changedFields', () => {
  it('바뀐 칸만, time·time_hint는 한 묶음', () => {
    expect(changedFields(base, { ...base })).toEqual({});
    expect(changedFields(base, { ...base, title: '치과' })).toEqual({ title: '치과' });
    expect(changedFields(base, { ...base, time: null, timeHint: 'evening' })).toEqual({
      time: null,
      timeHint: 'evening',
    });
  });
  it('B가 매일에 weekdays: null을 줘도 바뀐 것으로 보지 않음', () => {
    const daily = { ...base, repeat: { freq: 'daily' as const, weekdays: null } };
    expect(changedFields(daily, { ...daily, repeat: { freq: 'daily' } })).toEqual({});
    const weekly = { ...base, repeat: { freq: 'weekly' as const, weekdays: ['MON', 'THU'] } };
    expect(changedFields(weekly, { ...weekly, repeat: { freq: 'weekly', weekdays: ['THU', 'MON'] } })).toEqual({});
    expect(changedFields(weekly, { ...weekly, repeat: null })).toEqual({ repeat: null });
  });
});
