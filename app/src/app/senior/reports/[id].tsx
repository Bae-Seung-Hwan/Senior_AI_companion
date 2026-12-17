import { router, Stack, useLocalSearchParams } from 'expo-router';
import { useCallback } from 'react';

import { fetchSeniorReport } from '@/api/b';
import { Api } from '@/api/config';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { SeniorReportView } from '@/components/SeniorReportView';
import { Txt } from '@/components/Txt';
import { REPORT_GONE, reportDayTitle } from '@/lib/seniorReport';
import { todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

/** R1 그날의 하루 요약 (#30). R2 지난 요약 목록에서 들어옴. 보호자의 "열어 본 기록"은 남기지 않음 */
export default function SeniorReportScreen() {
  const { id: raw } = useLocalSearchParams<{ id: string | string[] }>();
  // 같은 이름 파라미터가 겹치면 배열로 올 수 있음
  const id = Array.isArray(raw) ? raw[0] : raw;
  // id가 비면 목록 경로(`/senior/reports/`)를 부르게 되므로 묻지 않고 없는 요약으로 봄
  const load = useCallback(async () => (id ? fetchSeniorReport(Api.demoSeniorId, id) : null), [id]);
  const [state, reload, stale, checking] = useLoad(load);
  const report = state.status === 'ok' ? state.data : null;

  return (
    <>
      <Stack.Screen options={{ title: report ? `${reportDayTitle(report.date, todayIn())} 하루` : '하루 요약' }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' && !report && (
          <>
            <Txt variant="large">{REPORT_GONE}</Txt>
            <LinkButton label="지난 요약" hint="지난 요약 목록으로 돌아갑니다" onPress={() => router.canGoBack() ? router.back() : router.replace('/senior/reports/past')} />
          </>
        )}
        {report && <SeniorReportView report={report} onRetry={stale ? reload : undefined} checking={checking} />}
      </Screen>
    </>
  );
}
