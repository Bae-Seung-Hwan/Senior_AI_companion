/**
 * G3 하루 요약 상세의 칸 고르기 (#51, 구성안 `docs/screens/guardian.md` G3).
 * 공유하지 않은 항목은 칸 자체를 그리지 않습니다 (제목·빈 칸·잠금 표시 없음, "감시 느낌 피하기").
 */
import type { GuardianReport, MoodLevel } from '@/api/b';

/** 경고처럼 보이지 않게 말로만 (색·얼굴 아이콘 없음) */
export const MOOD_TEXT: Record<MoodLevel, string> = {
  good: '좋으셨어요',
  normal: '평소 같으셨어요',
  low: '조금 가라앉으셨어요',
};

export type ReportSection = {
  key: 'schedule' | 'health' | 'mood';
  title: string;
  /** A가 보낸 문장 그대로 + 붙는 줄 ("끝낸 할 일 2개", "하루 기분: 좋으셨어요") */
  lines: string[];
};

/**
 * 보여 줄 칸을 일정 → 건강 → 기분 순서로. 내용이 없는 칸은 건너뜀.
 * sections 문장은 다듬지 않고 받은 그대로 둡니다 (A 동의).
 */
export function reportSections(r: Pick<GuardianReport, 'sections' | 'completedTodos' | 'moodLevel'>): ReportSection[] {
  const out: ReportSection[] = [];

  const schedule = [r.sections.schedule, r.completedTodos ? `끝낸 할 일 ${r.completedTodos}개` : null];
  if (schedule.some(Boolean)) out.push({ key: 'schedule', title: '일정', lines: schedule.filter((l): l is string => !!l) });

  if (r.sections.health) out.push({ key: 'health', title: '건강', lines: [r.sections.health] });

  const mood = [r.sections.mood, r.moodLevel ? `하루 기분: ${MOOD_TEXT[r.moodLevel]}` : null];
  if (mood.some(Boolean)) out.push({ key: 'mood', title: '기분', lines: mood.filter((l): l is string => !!l) });

  return out;
}
