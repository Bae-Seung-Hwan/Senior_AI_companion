import type { Recommendation } from '@/api/companion';
import type { TodoKind } from '@/api/b';

/**
 * 오늘의 추천 화면(#34)의 문구와 규칙. 추천하는 말은 모두 A가 만든 그대로 쓰고(건강 효과 검사를 거침),
 * 앱은 묶는 말과 안내만 합니다.
 */

export const NO_RECOMMENDATIONS = '오늘은 드릴 추천이 아직 없어요. AI와 이야기를 나누시면 맞는 걸 찾아 드릴게요.';
/** Open-Meteo 출처 표시 (CC BY 4.0). A가 추천에 오늘 날씨를 씀 (#32) */
export const WEATHER_CREDIT = '날씨 정보: Open-Meteo';
/** 상세를 링크로 바로 열었거나 앱을 다시 켜서 목록이 없을 때 */
export const RECOMMENDATION_GONE = '추천을 찾지 못했어요. 오늘의 추천을 다시 열어 주세요.';

const COUNT = ['', '한', '두', '세', '네', '다섯'];

/** 목록 읽어 주기: "오늘의 추천은 두 가지예요. 수중 걷기. …. 동네 산책. …" (모임 안내는 상세에서) */
export function listSpeech(recs: Recommendation[]): string {
  if (recs.length === 0) return NO_RECOMMENDATIONS;
  const count = COUNT[recs.length] ?? String(recs.length);
  return [`오늘의 추천은 ${count} 가지예요.`, ...recs.map((r) => `${r.activity}. ${r.say}`)].join(' ');
}

/** "할 일로 적어 두기"로 T3 손으로 추가에 채워 넘길 이름·종류. 모임은 일정, 그 밖은 할 일 */
export function todoDraft(rec: Recommendation): { title: string; kind: TodoKind } {
  return rec.meetup ? { title: rec.meetup.title, kind: 'appointment' } : { title: rec.activity, kind: 'task' };
}

/** 남은 자리. 다 찼으면 null (A는 다 찬 모임을 추천하지 않지만 그 사이 찰 수 있음) */
export function seatsLeft(rec: Recommendation): number | null {
  if (!rec.meetup) return null;
  const left = rec.meetup.capacity - rec.meetup.joinedCount;
  return left > 0 ? left : null;
}

// 목록 화면이 받은 추천을 상세 화면이 씀. A는 추천에 ID를 주지 않고, 다시 받으면 모임이 바뀔 수 있어서
// 상세에서 다시 부르지 않고 누른 그 추천을 그대로 보여 줌
let shown: Recommendation[] = [];

export function rememberRecommendations(recs: Recommendation[]): void {
  shown = recs;
}

export function recommendationAt(index: number): Recommendation | null {
  return Number.isInteger(index) && index >= 0 ? (shown[index] ?? null) : null;
}
