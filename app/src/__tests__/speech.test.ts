import { dateLabel, repeatLabel, seniorName, timePhrase, todoTimeLabel, todayIn } from '@/lib/speech';

describe('timePhrase: #77 "시각 읽는 법" 표 (A speech.time_phrase와 같아야 함)', () => {
  it.each([
    [0, 0, '밤 12시'],
    [0, 5, '밤 12시 5분'],
    [0, 30, '밤 12시 반'],
    [5, 30, '새벽 5시 반'],
    [8, 0, '오전 8시'],
    [12, 0, '낮 12시'],
    [12, 30, '낮 12시 반'],
    [15, 30, '오후 3시 반'],
    [21, 5, '오후 9시 5분'],
  ])('%i:%i → %s', (h, m, expected) => {
    expect(timePhrase(h, m)).toBe(expected);
  });
});

describe('todoTimeLabel', () => {
  it('시각으로 등록한 할 일은 시각만', () => {
    expect(todoTimeLabel({ nextAt: '2026-12-03T15:30:00+09:00', timeHint: null })).toBe('오후 3시 반');
  });
  it('때로 등록한 할 일은 때 이름 + (시각)', () => {
    expect(todoTimeLabel({ nextAt: '2026-12-03T08:00:00+09:00', timeHint: 'morning' })).toBe('아침 (오전 8시)');
    expect(todoTimeLabel({ nextAt: '2026-12-03T21:00:00+09:00', timeHint: 'bedtime' })).toBe('주무시기 전 (오후 9시)');
  });
  it('기기 시간대로 바꾸지 않음 (UTC로 와도 그 벽시계 그대로)', () => {
    expect(todoTimeLabel({ nextAt: '2026-12-03T06:30:00+00:00', timeHint: null })).toBe('오전 6시 반');
  });
  it('시각 미정은 null', () => {
    expect(todoTimeLabel({ nextAt: null, timeHint: null })).toBeNull();
  });
});

describe('repeatLabel', () => {
  it.each([
    [null, null],
    [{ freq: 'daily' as const }, '매일'],
    [{ freq: 'weekly' as const, weekdays: ['MON', 'THU'] }, '매주 월·목요일'],
  ])('%j → %s', (repeat, expected) => {
    expect(repeatLabel(repeat)).toBe(expected);
  });
});

describe('dateLabel', () => {
  const today = '2026-12-02'; // 수요일
  it.each([
    ['2026-12-01', '어제'],
    ['2026-12-02', '오늘'],
    ['2026-12-03', '내일'],
    ['2026-12-04', '모레'],
    ['2026-12-06', '12월 6일 (일)'],
    ['2027-01-01', '2027년 1월 1일 (금)'],
    ['2027-12-06', '2027년 12월 6일 (월)'],
    ['2025-12-25', '2025년 12월 25일 (목)'],
  ])('%s → %s', (date, expected) => {
    expect(dateLabel(date, today)).toBe(expected);
  });
});

it('todayIn: 한국 시각 기준 날짜 (UTC 15시 = 다음 날 0시)', () => {
  expect(todayIn('Asia/Seoul', new Date('2026-12-02T15:00:00Z'))).toBe('2026-12-03');
  expect(todayIn('Asia/Seoul', new Date('2026-12-02T14:59:00Z'))).toBe('2026-12-02');
});

it('seniorName: display_name이 없으면 "null"이 아니라 대신 쓸 말', () => {
  expect(seniorName('김영자 님')).toBe('김영자 님');
  expect(seniorName(null)).toBe('어르신');
});
