import { router, Stack } from 'expo-router';
import { useCallback } from 'react';

import { fetchSeniorReports } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { listSpeech, NO_REPORTS, reportDayShort } from '@/lib/seniorReport';
import { todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';
import { useReadAloud } from '@/lib/useReadAloud';

/**
 * R2 지난 요약 목록 (#30). 날짜 + brief만, 최근 날짜부터. 누르면 그날의 R1.
 * 요약이 없는 날은 줄을 만들지 않음 ("대화 없음"은 숙제를 안 한 것처럼 느껴져서).
 */
export default function SeniorPastReports() {
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchSeniorReports(userId), [userId]);
  const [state, reload] = useLoad(load);
  const { reading, toggle } = useReadAloud();
  const today = todayIn();

  const body = () => {
    if (state.status === 'loading') return <Loading />;
    if (state.status === 'error') return <LoadFailed onRetry={reload} />;
    const reports = state.data;
    if (reports.length === 0) return <Txt variant="large">{NO_REPORTS}</Txt>;
    return (
      <>
        <BigButton
          label={reading ? '그만 읽기' : '🔊 읽어 주기'}
          hint="최근 요약을 소리로 읽어 드립니다"
          onPress={() => toggle(listSpeech(reports, today))}
        />
        {reports.map((r) => {
          const day = reportDayShort(r.date, today);
          return (
            <Card
              key={r.reportId}
              label={`${day}. ${r.brief}`}
              onPress={() => router.push({ pathname: '/senior/reports/[id]', params: { id: r.reportId } })}
            >
              <Txt variant="secondary">{day}</Txt>
              <Txt variant="large">{r.brief}</Txt>
            </Card>
          );
        })}
      </>
    );
  };

  return (
    <>
      <Stack.Screen options={{ title: '지난 요약' }} />
      <Screen>{body()}</Screen>
    </>
  );
}
