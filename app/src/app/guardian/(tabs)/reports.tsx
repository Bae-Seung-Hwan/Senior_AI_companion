import { router, Stack } from 'expo-router';
import { useCallback } from 'react';

import { fetchGuardianReports, fetchGuardianSenior } from '@/api/b';
import { Api } from '@/api/config';
import { CallButton } from '@/components/CallButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { dateLabel, seniorName, todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

export default function GuardianReportsScreen() {
  const load = useCallback(() => fetchGuardianReports(Api.demoGuardianId, Api.demoSeniorId), []);
  const [state, reload] = useLoad(load);
  const loadSenior = useCallback(() => fetchGuardianSenior(Api.demoGuardianId, Api.demoSeniorId), []);
  const [senior] = useLoad(loadSenior);
  const profile = senior.status === 'ok' ? senior.data : null;
  const today = todayIn();

  return (
    <>
      <Stack.Screen options={{ headerTitle: `${seniorName(profile?.seniorName ?? null)} 하루 요약` }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' && (
          <>
            {state.data.length === 0 && <Txt>아직 받은 하루 요약이 없어요</Txt>}
            {state.data.map((report) => {
              const date = dateLabel(report.date, today);
              const unread = report.openedAt === null;
              return (
                <Card
                  key={report.reportId}
                  label={`${unread ? '안 읽은 요약, ' : ''}${date}, ${report.brief}`}
                  onPress={() => router.push({ pathname: '/guardian/reports/[id]', params: { id: report.reportId } })}
                >
                  <Txt variant="large">{unread ? `● ${date}` : date}</Txt>
                  <Txt>{report.brief}</Txt>
                </Card>
              );
            })}
          </>
        )}
        <CallButton label="어르신께 전화" number={profile?.phone ?? null} hint="휴대폰 전화 앱을 엽니다" />
      </Screen>
    </>
  );
}
