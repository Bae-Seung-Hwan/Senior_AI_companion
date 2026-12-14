/**
 * 어르신 하루 요약 R1·R2의 글자와 읽어 주기 (#30, 구성안 `docs/screens/senior-reports.md`).
 * 요약 문장은 A가 검사해서 보낸 그대로 씁니다 (보호자 G3과 같은 문장).
 */
import type { ReportSectionKey, SeniorReport, SeniorReportSummary, ShareState } from '@/api/b';
import { josa } from '@/lib/todoText';

export const NO_REPORTS = '아직 하루 요약이 없어요. AI와 이야기를 나눈 날 저녁에 만들어져요.';
export const REPORT_GONE = '이 요약을 찾지 못했어요.';
/** 다시 불러오기가 실패해 공유 상태를 지금 값으로 확인하지 못했을 때 (예전 값을 지금처럼 말하지 않게) */
export const SHARE_UNKNOWN = '가족에게 무엇이 보였는지는 지금 확인하지 못했어요.';
/** 화면에 돌아와 다시 받는 중 (받기 전에는 예전 공유 상태를 보여 주거나 읽지 않음) */
export const SHARE_CHECKING = '가족에게 무엇이 보였는지 확인하고 있어요.';


const WEEKDAY = '일월화수목금토';

function utcDay(date: string): Date {
  return new Date(Date.UTC(+date.slice(0, 4), +date.slice(5, 7) - 1, +date.slice(8, 10)));
}

/** 해가 다르면 연도를 붙임 (A `date_phrase`·`dateLabel`과 같게) */
function yearPrefix(date: string, today: string): string {
  return date.slice(0, 4) === today.slice(0, 4) ? '' : `${+date.slice(0, 4)}년 `;
}

/**
 * R1 제목: "12월 8일 월요일". 오늘 것이어도 "오늘"이라고 쓰지 않음 (지난 요약과 같은 모양, 구성안 R1 "날짜")
 */
export function reportDayTitle(date: string, today: string): string {
  const d = utcDay(date);
  return `${yearPrefix(date, today)}${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${WEEKDAY[d.getUTCDay()]}요일`;
}

/** R2 한 줄의 날짜: "12월 8일 (월)". "어제"·"오늘"로 바꾸지 않음 */
export function reportDayShort(date: string, today: string): string {
  const d = utcDay(date);
  return `${yearPrefix(date, today)}${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 (${WEEKDAY[d.getUTCDay()]})`;
}

/** 칸 제목. 보호자 G3의 "일정·건강" 대신 쉬운 말 */
export const SECTION_TITLE: Record<ReportSectionKey, string> = { schedule: '한 일', health: '몸', mood: '기분' };

/** 공유 표시를 소리로 묶어 읽을 때의 이름 ("몸은"보다 "몸 이야기는"이 자연스러움) */
const SECTION_SPOKEN: Record<ReportSectionKey, string> = { schedule: '한 일', health: '몸 이야기', mood: '기분' };

/** 보호자 호칭. B가 못 줬으면 "가족" */
function guardianWord(r: Pick<SeniorReport, 'guardianLabel'>): string {
  return r.guardianLabel || '가족';
}

const SHARE_TAIL: Record<ShareState, (who: string) => string> = {
  delivered: (who) => `${who}에게도 보였어요`,
  pending: (who) => `${who}에게 갈 거예요`,
  private: () => '나만 봐요',
};

export type SeniorSection = {
  key: ReportSectionKey;
  title: string;
  /** A가 보낸 문장 그대로 + "끝낸 할 일 N개" */
  lines: string[];
  /** "따님에게도 보였어요" / "따님에게 갈 거예요" / "나만 봐요". 보호자가 없으면 null */
  share: string | null;
  shareState: ShareState | null;
  /** 기분 문장은 없고 기분 정도(`mood_level`)만 보호자에게 간 칸. 정도 값은 어르신 화면에 보이지 않음 */
  levelOnly: boolean;
};

/**
 * 보여 줄 칸을 한 일 → 몸 → 기분 순서로 (보호자 G3과 같은 순서). 내용이 없는 칸은 건너뜀.
 * 공유 범위로 거르지 않습니다: 내 정보는 내가 다 봄.
 *
 * 기분은 예외: A는 기분 문장이 비어도 기분 정도(`mood_level`)를 늘 보내고(명세 3), 기분을 공유했으면 보호자 G3에
 * 그 정도가 보입니다. 그래서 문장이 없어도 공유했으면 칸을 두고 "기분 정도만 따님에게도 보였어요"라고 알립니다.
 * 정도 값 자체는 받지도 보여 주지도 않습니다 (#120 B 리뷰).
 */
export function seniorSections(
  r: Pick<SeniorReport, 'sections' | 'completedTodos' | 'shared' | 'guardianLabel'>,
): SeniorSection[] {
  const lines: Record<ReportSectionKey, (string | null | undefined)[]> = {
    schedule: [r.sections.schedule, r.completedTodos ? `끝낸 할 일 ${r.completedTodos}개` : null],
    health: [r.sections.health],
    mood: [r.sections.mood],
  };
  const who = guardianWord(r);
  return (['schedule', 'health', 'mood'] as const).flatMap((key) => {
    const shown = lines[key].filter((l): l is string => !!l);
    // 보호자는 있는데 칸 상태를 모르면 공유하지 않은 것으로 봄 (보여 준 적 없는 것을 "보였어요"라고 하지 않게)
    const state = r.shared ? (r.shared[key] ?? 'private') : null;
    const levelOnly = key === 'mood' && shown.length === 0 && (state === 'delivered' || state === 'pending');
    if (shown.length === 0 && !levelOnly) return [];
    const tail = state && SHARE_TAIL[state](who);
    return [{
      key,
      title: SECTION_TITLE[key],
      lines: shown,
      share: levelOnly ? `기분 정도만 ${tail}` : tail,
      shareState: state,
      levelOnly,
    }];
  });
}

/** "한 일", "한 일과 기분", "한 일, 몸 이야기와 기분" */
function joinNames(names: string[]): string {
  if (names.length === 1) return names[0];
  const head = names.slice(0, -1).join(', ');
  return `${head}${josa(head, '과', '와')} ${names[names.length - 1]}`;
}

/**
 * 공유 표시를 소리로는 한 번에 묶어서: "한 일과 기분은 따님에게도 보였어요. 몸 이야기는 나만 봐요."
 * 칸마다 되풀이하면 길어서입니다 (구성안 R1 "읽어 주기"). 보호자가 없으면 빈 말
 */
export function shareSpeech(sections: SeniorSection[], r: Pick<SeniorReport, 'guardianLabel'>): string {
  const who = guardianWord(r);
  return (['delivered', 'pending', 'private'] as const)
    .map((state) => {
      const names = sections
        .filter((s) => s.shareState === state)
        .map((s) => (s.levelOnly ? '기분 정도' : SECTION_SPOKEN[s.key]));
      if (names.length === 0) return null;
      const subject = joinNames(names);
      return `${subject}${josa(subject, '은', '는')} ${SHARE_TAIL[state](who)}.`;
    })
    .filter(Boolean)
    .join(' ');
}

/** 문장 끝에 마침표가 없으면 붙임 (이어 읽을 때 쉬는 자리) */
function sentence(text: string): string {
  const t = text.trim();
  return /[.!?。]$/.test(t) ? t : `${t}.`;
}

/**
 * R1 읽어 주기: 날짜 → brief → 칸마다 "제목. 문장." → 공유 표시 묶음.
 * `shareNote`: 공유 상태를 지금 값으로 모를 때(다시 받는 중 SHARE_CHECKING, 실패 SHARE_UNKNOWN) 공유 표시 대신 읽을 말
 */
export function reportSpeech(r: SeniorReport, today: string, shareNote: string | null = null): string {
  const sections = seniorSections(shareNote ? { ...r, shared: null } : r);
  return [
    `${reportDayTitle(r.date, today)} 하루.`,
    sentence(r.brief),
    ...sections.filter((s) => s.lines.length > 0).map((s) => [`${s.title}.`, ...s.lines.map(sentence)].join(' ')),
    shareNote ?? shareSpeech(sections, r),
  ]
    .filter(Boolean)
    .join(' ');
}

const COUNT_WORD = ['', '한', '두', '세', '네', '다섯'];

/** 목록 읽어 주기에서 앞의 몇 개만 읽을지 (개수를 우리말로 읽을 수 있는 만큼) */
const LIST_SPEECH_COUNT = COUNT_WORD.length - 1;

/**
 * R2 읽어 주기: "최근 요약은 세 개예요. 12월 8일 (월), …" 앞의 다섯 개만 읽고, 더 있으면
 * "더 들으시려면 듣고 싶은 날을 눌러 주세요." (구성안 R2. R2 화면에서 읽으므로 날짜 줄을 누르라고 함)
 */
export function listSpeech(reports: SeniorReportSummary[], today: string): string {
  if (reports.length === 0) return NO_REPORTS;
  const read = reports.slice(0, LIST_SPEECH_COUNT);
  const more = reports.length > LIST_SPEECH_COUNT;
  const head = more
    ? `최근 요약 ${COUNT_WORD[LIST_SPEECH_COUNT]} 개를 읽어 드릴게요.`
    : `최근 요약은 ${COUNT_WORD[read.length]} 개예요.`;
  return [
    head,
    ...read.map((r) => `${reportDayShort(r.date, today).replace(/ \(.\)$/, '')}, ${sentence(r.brief)}`),
    more ? '더 들으시려면 듣고 싶은 날을 눌러 주세요.' : null,
  ]
    .filter(Boolean)
    .join(' ');
}
