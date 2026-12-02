import { useCallback } from 'react';

import { fetchAlerts, fetchGuardianReports, fetchSenior, type GuardianAlert } from '@/api/b';
import { Api } from '@/api/config';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { dateLabel, seniorName, todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

/** G5 "어르신 반응 문구" (#76). 사기의 dismissed는 "괜찮다고"라고 쓰지 않음 */
function responseText(a: GuardianAlert): string {
  switch (a.userResponse) {
    case 'pending':
      return '아직 대답하지 않으셨어요';
    case 'guardian_check_requested':
      return '가족에게 확인해 보겠다고 하셨어요';
    case 'guardian_call_requested':
      return '보호자 전화를 원하셨어요';
    case 'call_119_requested':
      return '119 연결을 고르셨어요';
    case 'dismissed':
      return a.type === 'fraud' ? '확인은 필요 없다고 하셨어요' : '괜찮다고 하셨어요';
    case 'no_response':
      return '대답이 없으셨어요';
    default:
      return '';
  }
}

async function loadHome(seniorId: string) {
  const [senior, reports, alerts] = await Promise.all([
    fetchSenior(seniorId),
    fetchGuardianReports(seniorId),
    fetchAlerts(seniorId),
  ]);
  return { senior, reports, alerts };
}

/**
 * G1 보호자 홈 (#51, 구성안 `docs/screens/guardian.md`).
 * 뼈대: 진행 중 긴급 알림 배너 + 요약 목록. G3 요약 상세, G5 알림 상세, 어르신께 전화 버튼은 다음 PR.
 */
export default function GuardianHome() {
  const load = useCallback(() => loadHome(Api.demoSeniorId), []);
  const [state, reload] = useLoad(load);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;

  const { senior, reports, alerts } = state.data;
  const name = seniorName(senior.displayName);
  const open = alerts.filter((a) => a.userResponse === 'pending' || a.userResponse === 'no_response');
  const today = todayIn();

  return (
    <Screen>
      <Txt variant="title">{name}</Txt>

      {open.map((a) => (
        <Card key={a.alertId} tone="urgent">
          <Txt variant="large">{a.type === 'fraud' ? '사기 의심' : '응급'}</Txt>
          <Txt>{responseText(a)}</Txt>
        </Card>
      ))}

      {reports.length === 0 ? (
        <Txt variant="secondary">아직 받은 하루 요약이 없어요</Txt>
      ) : (
        reports.map((r) => (
          <Card key={r.reportId}>
            <Txt variant="secondary">{dateLabel(r.date, today)} 하루 요약</Txt>
            <Txt variant="large">{r.brief}</Txt>
          </Card>
        ))
      )}
    </Screen>
  );
}
