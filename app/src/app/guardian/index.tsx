import { router } from 'expo-router';
import { useCallback } from 'react';

import { fetchAlerts, fetchGuardianReports, fetchGuardianSenior } from '@/api/b';
import { Api } from '@/api/config';
import { CallButton } from '@/components/CallButton';
import { Card } from '@/components/Card';
import { GuardianPushRegistration } from '@/components/GuardianPushRegistration';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { alertTypeLabel, responseText } from '@/lib/guardianAlert';
import { ongoingAlerts } from '@/lib/guardianHome';
import { dateLabel, seniorName, todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

/**
 * 요약·알림은 꼭 있어야 하고, 어르신 정보(호칭·번호)는 없어도 "어르신"·번호 없음으로 대신 씀.
 * 호칭만 못 받았다고 긴급 배너까지 안 보이면 안 되어서 따로 받습니다 (#83 A 리뷰)
 */
export async function loadHome(guardianId: string, seniorId: string) {
  const [senior, reports, alerts] = await Promise.allSettled([
    fetchGuardianSenior(guardianId, seniorId),
    fetchGuardianReports(guardianId, seniorId),
    fetchAlerts(guardianId, seniorId),
  ]);
  if (reports.status === 'rejected') throw reports.reason;
  if (alerts.status === 'rejected') throw alerts.reason;
  return {
    senior: senior.status === 'fulfilled' ? senior.value : null,
    reports: reports.value,
    alerts: alerts.value,
  };
}

/**
 * G1 보호자 홈 (#51, 구성안 `docs/screens/guardian.md`).
 * 진행 중 긴급 알림 배너와 최근 요약에서 상세로, 지난 요약과 긴급 알림 기록에서 목록으로 이동.
 * 호칭·번호는 `GET /guardian/seniors`. 번호가 없으면 전화 버튼을 누를 때 안내.
 */
export default function GuardianHome() {
  const load = useCallback(() => loadHome(Api.demoGuardianId, Api.demoSeniorId), []);
  const [state, reload] = useLoad(load);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;

  const { senior, reports, alerts } = state.data;
  const latestReport = reports[0];
  const name = seniorName(senior?.seniorName ?? null);
  const open = ongoingAlerts(alerts);
  const today = todayIn();

  return (
    <Screen>
      <Txt variant="title">{name}</Txt>
      <GuardianPushRegistration userId={Api.demoGuardianId} />

      {open.map((a) => (
        <Card
          key={a.alertId}
          tone="urgent"
          label={`긴급 알림 ${alertTypeLabel(a.type)}, ${responseText(a)}. 자세히 보기`}
          onPress={() => router.push({ pathname: '/guardian/alerts/[id]', params: { id: a.alertId } })}
        >
          <Txt variant="large">{alertTypeLabel(a.type)}</Txt>
          <Txt>{responseText(a)}</Txt>
          <Txt variant="secondary">자세히 보기 ›</Txt>
        </Card>
      ))}

      <CallButton label="어르신께 전화" number={senior?.phone ?? null} hint="휴대폰 전화 앱을 엽니다" />
      <LinkButton label="요약 받는 시간 설정" onPress={() => router.push('/guardian/settings')} />

      {latestReport ? (
        <Card
          label={`${dateLabel(latestReport.date, today)} 하루 요약 보기: ${latestReport.brief}`}
          onPress={() => router.push({ pathname: '/guardian/reports/[id]', params: { id: latestReport.reportId } })}
        >
          <Txt variant="secondary">{dateLabel(latestReport.date, today)} 하루 요약</Txt>
          <Txt variant="large">{latestReport.brief}</Txt>
          <Txt variant="secondary">요약 보기 ›</Txt>
        </Card>
      ) : (
        <Txt variant="secondary">아직 받은 하루 요약이 없어요</Txt>
      )}
      <LinkButton label="지난 요약" onPress={() => router.push('/guardian/reports')} />
      <LinkButton label="긴급 알림 기록" onPress={() => router.push('/guardian/alerts')} />
    </Screen>
  );
}
