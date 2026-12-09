import { router, Stack } from 'expo-router';
import { useCallback } from 'react';

import { fetchRecommendations } from '@/api/companion';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { listSpeech, NO_RECOMMENDATIONS, rememberRecommendations, WEATHER_CREDIT } from '@/lib/recommend';
import { useLoad } from '@/lib/useLoad';
import { useReadAloud } from '@/lib/useReadAloud';

/**
 * 오늘의 추천 (#34). A `GET /recommendations`가 최근 대화·관심사·오늘 날씨로 만든 활동 2~3개.
 * 카드를 누르면 상세(모임 안내, 할 일로 적어 두기). 어르신 홈이 생기면 이 카드 목록을 홈에 둡니다.
 * 추천하는 말은 A가 만든 그대로 보여 주고 읽습니다 (건강 효과 표현 검사를 거침, 명세 5).
 */
export default function Recommendations() {
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchRecommendations(userId), [userId]);
  const [state, reload] = useLoad(load, rememberRecommendations);
  const { reading, toggle } = useReadAloud();

  const body = () => {
    if (state.status === 'loading') return <Loading />;
    if (state.status === 'error') return <LoadFailed onRetry={reload} />;
    const recs = state.data;
    return (
      <>
        <BigButton
          label={reading ? '그만 읽기' : '🔊 읽어 주기'}
          hint="오늘의 추천을 소리로 읽어 드립니다"
          onPress={() => toggle(listSpeech(recs))}
        />
        {recs.length === 0 && <Txt variant="large">{NO_RECOMMENDATIONS}</Txt>}
        {recs.map((r, i) => (
          <Card
            key={`${i}-${r.activity}`}
            label={`${r.activity}. ${r.say}`}
            onPress={() => router.push({ pathname: '/senior/recommendations/[index]', params: { index: String(i) } })}
          >
            <Txt variant="large">{r.activity}</Txt>
            <Txt>{r.say}</Txt>
            {r.meetup && <Txt variant="secondary">근처 모임: {r.meetup.title}</Txt>}
            <Txt variant="secondary">자세히 보기 &gt;</Txt>
          </Card>
        ))}
        <Txt variant="secondary">{WEATHER_CREDIT}</Txt>
      </>
    );
  };

  return (
    <>
      <Stack.Screen options={{ title: '오늘의 추천' }} />
      <Screen>{body()}</Screen>
    </>
  );
}
