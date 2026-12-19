import type { JoinedMeetup, MeetupDetail, MeetupEmptyReason, MeetupList } from '@/api/b';
import type { Meetup } from '@/api/companion';
import { timePhrase, wallClock } from '@/lib/speech';
import { fullDateLabel } from '@/lib/todoText';

/** 동네 모임 화면(#55, `docs/screens/senior-meetups.md`)의 문구. 순수 함수만 둠 */

export const SAFETY_NOTICE =
  '처음 만날 때는 주민센터나 도서관처럼 사람이 많은 곳에서 만나세요. 돈을 빌려 달라거나 투자하라고 하면 응하지 마세요.';
export const MEETUP_GONE = '지금은 볼 수 없는 모임이에요.';
export const JOINED = '참여하기로 했어요.';
export const LEFT = '참여를 취소했어요.';
export const JOIN_FAILED = '지금은 참여하지 못했어요. 잠시 뒤 다시 눌러 주세요.';
export const LEAVE_FAILED = '지금은 취소하지 못했어요. 잠시 뒤 다시 눌러 주세요.';
/** 응답을 못 받아 B에 적혔는지 모를 때. 다시 받아 보고 결과를 말함 */
export const UNSURE = '잘 됐는지 확인하지 못했어요. 잠시 뒤 이 화면을 다시 열어 확인해 주세요.';
export const HOST_GONE = '모임을 연 분이 이용을 멈췄어요. 모임에 가지 않으시는 게 좋아요.';
export const JOINED_LOAD_FAILED = '참여하기로 한 모임은 지금 불러오지 못했어요.';
export const JOINED_STALE = '새로 확인하지 못했어요. 조금 전에 본 모임이에요.';
export const LIST_LOAD_FAILED = '추천할 모임은 지금 불러오지 못했어요.';
export const FULL = '자리가 다 찼어요.';
export const CLOSED = '모집이 끝난 모임이에요.';

export const EMPTY: Record<MeetupEmptyReason, string> = {
  no_region: '사는 동네를 정하시면 근처 모임을 찾아 드려요.',
  no_interest: '아직 좋아하시는 것을 몰라요. 말벗과 이야기를 나누시면 맞는 모임을 찾아 드려요.',
  no_match: '지금은 맞는 모임이 없어요. 나중에 다시 봐 주세요.',
};

/** 모르는 이유(B가 나중에 늘릴 수 있음)는 맞는 모임 없음으로 */
export const emptyText = (reason: MeetupEmptyReason | null) => EMPTY[reason ?? 'no_match'] ?? EMPTY.no_match;

/** "12월 20일 일요일 (내일) 오전 10시 반" */
export function meetupWhen(m: Pick<Meetup, 'startsAt'>, today: string): string {
  const c = wallClock(m.startsAt);
  return c ? `${fullDateLabel(c.date, today)} ${timePhrase(c.hour, c.minute)}` : '';
}

/** "6명 참여 · 자리 4개 남음" */
export function seatsText(m: Pick<Meetup, 'capacity' | 'joinedCount'>): string {
  const left = m.capacity - m.joinedCount;
  return `${m.joinedCount}명 참여 · ${left > 0 ? `자리 ${left}개 남음` : '자리 없음'}`;
}

/** 새로 참여할 수 없는 까닭. 참여할 수 있으면 null */
export function cannotJoin(m: MeetupDetail): string | null {
  if (!m.isOpen) return CLOSED;
  return m.joinedCount >= m.capacity ? FULL : null;
}

const one = (m: Meetup, today: string) => `${m.title}. ${meetupWhen(m, today)}, ${m.placeName}.`;

/** 목록 읽어 주기. 못 받은 것(null)은 못 받았다고 말함 */
export function listSpeech(joined: JoinedMeetup[] | null, list: MeetupList | null, today: string): string {
  return [
    ...(joined === null ? [JOINED_LOAD_FAILED] : []),
    ...(joined?.length
      ? ['참여하기로 한 모임이에요.', ...joined.map((m) => `${one(m, today)}${m.hostActive ? '' : ` ${HOST_GONE}`}`)]
      : []),
    ...(list === null
      ? [LIST_LOAD_FAILED]
      : list.meetups.length
        ? ['이런 모임은 어떠세요?', ...list.meetups.map((m) => one(m, today))]
        : [emptyText(list.emptyReason)]),
  ].join(' ');
}

export function detailSpeech(m: MeetupDetail, today: string): string {
  return `${one(m, today)} ${m.hostActive ? '' : `${HOST_GONE} `}${seatsText(m).replace(' · ', ', ')}. ${SAFETY_NOTICE}`;
}
