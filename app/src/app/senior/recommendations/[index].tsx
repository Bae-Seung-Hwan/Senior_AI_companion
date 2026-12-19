import { router, Stack, useLocalSearchParams } from 'expo-router';

import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LinkButton } from '@/components/LinkButton';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { RECOMMENDATION_GONE, recommendationAt, seatsLeft, todoDraft, WEATHER_CREDIT } from '@/lib/recommend';
import { josa } from '@/lib/todoText';
import { useReadAloud } from '@/lib/useReadAloud';

/**
 * 추천 상세 (#34). 활동을 권하는 말 + 근처 모임 안내(B가 준 날짜·장소·자리 그대로) + 돈 이야기 안내.
 * 관심 있으면 "할 일로 적어 두기"로 T3 손으로 추가를 이름·종류를 채워 엶 (날짜·시각은 어르신이 고름).
 * 모임 참여는 모임 상세(#55)에서 합니다 (명세 5: 앱에서 어르신이 직접).
 */
export default function RecommendationDetail() {
  const { index: raw } = useLocalSearchParams<{ index: string | string[] }>();
  const rec = recommendationAt(Number(Array.isArray(raw) ? raw[0] : raw));
  const { reading, toggle } = useReadAloud();

  if (!rec) {
    return (
      <>
        <Stack.Screen options={{ title: '추천' }} />
        <Screen>
          <Txt variant="large">{RECOMMENDATION_GONE}</Txt>
          <LinkButton label="오늘의 추천" hint="추천 목록을 다시 엽니다" onPress={() => router.replace('/senior/recommendations')} />
        </Screen>
      </>
    );
  }

  const seats = seatsLeft(rec);
  const draft = todoDraft(rec);
  const meetupId = rec.meetup?.meetupId;
  return (
    <>
      <Stack.Screen options={{ title: rec.activity }} />
      <Screen>
        <BigButton
          label={reading ? '그만 읽기' : '🔊 읽어 주기'}
          hint="이 추천을 소리로 읽어 드립니다"
          onPress={() => toggle(rec.speech)}
        />
        <Txt variant="title">{rec.activity}</Txt>
        <Txt variant="large">{rec.say}</Txt>
        {rec.meetup && (
          <Card>
            <Txt variant="secondary">근처 모임</Txt>
            <Txt variant="large">{rec.meetup.title}</Txt>
            {rec.meetupSay && <Txt>{rec.meetupSay}</Txt>}
            <Txt variant="secondary">
              {rec.meetup.placeName}
              {seats !== null ? ` · 자리 ${seats}개 남음` : ''}
            </Txt>
          </Card>
        )}
        {rec.notice && <Txt>{rec.notice}</Txt>}
        {meetupId && (
          <LinkButton
            label="이 모임 자세히 보기"
            hint="모임을 보고 참여할 수 있습니다"
            onPress={() => router.push({ pathname: '/senior/meetups/[id]', params: { id: meetupId } })}
          />
        )}
        <BigButton
          label="할 일로 적어 두기"
          hint={`${draft.title}${josa(draft.title, '을', '를')} 할 일에 넣습니다. 날짜와 시각은 다음 화면에서 고릅니다`}
          onPress={() => router.push({ pathname: '/senior/todos/new', params: draft })}
        />
        <Txt variant="secondary">{WEATHER_CREDIT}</Txt>
      </Screen>
    </>
  );
}
