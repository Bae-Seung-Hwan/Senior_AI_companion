import { router, Stack } from 'expo-router';
import { useCallback, useRef } from 'react';

import { fetchJoinedMeetups, fetchMeetups, type JoinedMeetup, type MeetupList } from '@/api/b';
import type { Meetup } from '@/api/companion';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import {
  emptyText,
  HOST_GONE,
  JOINED_LOAD_FAILED,
  JOINED_STALE,
  LIST_LOAD_FAILED,
  listSpeech,
  meetupWhen,
  seatsText,
} from '@/lib/meetups';
import { todayIn } from '@/lib/speech';
import { useDayReload } from '@/lib/useDayReload';
import { useLoad } from '@/lib/useLoad';
import { useReadAloud } from '@/lib/useReadAloud';

type Shown = { list: MeetupList | null; joined: JoinedMeetup[] | null; joinedStale: boolean };

/**
 * 하나만 못 받았으면 받은 것은 보여 주고 못 받았다고 알림 (둘 다 실패해야 오류).
 * 참여한 모임은 못 받아도 조금 전에 보이던 것을 그대로 둠 (가는 길에 시각·장소를 잃지 않게)
 */
async function loadMeetups(userId: string, last: Shown | null): Promise<Shown> {
  const [list, joined] = await Promise.allSettled([fetchMeetups(userId), fetchJoinedMeetups(userId)]);
  if (list.status === 'rejected' && joined.status === 'rejected') throw list.reason;
  const got = joined.status === 'fulfilled';
  return {
    list: list.status === 'fulfilled' ? list.value : null,
    joined: got ? joined.value : (last?.joined ?? null),
    joinedStale: !got,
  };
}

/**
 * M1 동네 모임 (#55, `docs/screens/senior-meetups.md`). 참여하기로 한 모임 + 내 동네·관심사에 맞는 모임.
 * 카드를 누르면 상세(M2)에서 참여하거나 취소합니다.
 */
export default function Meetups() {
  const userId = Api.demoSeniorId;
  const last = useRef<Shown | null>(null);
  const load = useCallback(() => loadMeetups(userId, last.current), [userId]);
  const remember = useCallback((data: Shown) => {
    last.current = data;
  }, []);
  const [state, reload] = useLoad(load, remember);
  useDayReload(reload);
  const { reading, toggle } = useReadAloud();

  const body = () => {
    if (state.status === 'loading') return <Loading />;
    if (state.status === 'error') return <LoadFailed onRetry={reload} />;
    const { list, joined, joinedStale } = state.data;
    const today = todayIn();
    const card = (m: Meetup & { hostActive?: boolean }) => (
      <Card
        key={m.meetupId}
        label={`${m.title}. ${meetupWhen(m, today)}. ${m.placeName}. ${seatsText(m)}. ${m.hostActive === false ? `${HOST_GONE} ` : ''}자세히 보기`}
        onPress={() => router.push({ pathname: '/senior/meetups/[id]', params: { id: m.meetupId } })}
      >
        <Txt variant="large">{m.title}</Txt>
        <Txt>{meetupWhen(m, today)}</Txt>
        <Txt>{m.placeName}</Txt>
        <Txt variant="secondary">{seatsText(m)}</Txt>
        {m.hostActive === false && <Txt>{HOST_GONE}</Txt>}
        <Txt variant="secondary">자세히 보기 &gt;</Txt>
      </Card>
    );
    return (
      <>
        <BigButton
          label={reading ? '그만 읽기' : '🔊 읽어 주기'}
          hint="모임을 소리로 읽어 드립니다"
          onPress={() => toggle(listSpeech(joined, list, today))}
        />
        {joinedStale && !joined?.length && <Txt>{JOINED_LOAD_FAILED}</Txt>}
        {joined !== null && joined.length > 0 && (
          <>
            <Txt variant="title">참여하기로 한 모임</Txt>
            {joinedStale && <Txt>{JOINED_STALE}</Txt>}
            {joined.map(card)}
          </>
        )}
        <Txt variant="title">이런 모임은 어떠세요?</Txt>
        {list === null && <Txt>{LIST_LOAD_FAILED}</Txt>}
        {list?.meetups.map(card)}
        {list?.meetups.length === 0 && <Txt>{emptyText(list.emptyReason)}</Txt>}
        {list?.emptyReason === 'no_region' && (
          <LinkButton label="내 동네 정하기" hint="동네를 고르고 이 화면으로 돌아옵니다" onPress={() => router.push('/senior/region')} />
        )}
        {(list === null || joinedStale) && <BigButton label="다시 불러오기" onPress={reload} />}
      </>
    );
  };

  return (
    <>
      <Stack.Screen options={{ title: '동네 모임' }} />
      <Screen>{body()}</Screen>
    </>
  );
}
