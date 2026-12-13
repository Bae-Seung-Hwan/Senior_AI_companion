import { router, Stack } from 'expo-router';
import { useCallback } from 'react';

import { fetchAlerts, fetchGuardianSenior } from '@/api/b';
import { Api } from '@/api/config';
import { CallButton } from '@/components/CallButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { alertHeading, responseText } from '@/lib/guardianAlert';
import { seniorName, todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

export default function GuardianAlertsScreen() {
  const load = useCallback(() => fetchAlerts(Api.demoGuardianId, Api.demoSeniorId), []);
  const [state, reload] = useLoad(load);
  const loadSenior = useCallback(() => fetchGuardianSenior(Api.demoGuardianId, Api.demoSeniorId), []);
  const [senior] = useLoad(loadSenior);
  const profile = senior.status === 'ok' ? senior.data : null;
  const today = todayIn();

  return (
    <>
      <Stack.Screen options={{ title: `${seniorName(profile?.seniorName ?? null)} 긴급 알림 기록` }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' && (
          <>
            {state.data.length === 0 && <Txt>아직 받은 긴급 알림이 없어요</Txt>}
            {state.data.map((alert) => {
              const heading = alertHeading({ ...alert, detectedAt: alert.detectedAt ?? alert.receivedAt }, today);
              const response = responseText(alert);
              const high = alert.severity === 'high';
              return (
                <Card
                  key={alert.alertId}
                  label={`${high ? '높은 긴급도, ' : ''}${heading}, ${response}`}
                  onPress={() => router.push({ pathname: '/guardian/alerts/[id]', params: { id: alert.alertId } })}
                >
                  <Txt variant="large">{high ? `● ${heading}` : heading}</Txt>
                  <Txt>{response}</Txt>
                </Card>
              );
            })}
            <CallButton label="어르신께 전화" number={profile?.phone ?? null} hint="휴대폰 전화 앱을 엽니다" />
          </>
        )}
      </Screen>
    </>
  );
}
