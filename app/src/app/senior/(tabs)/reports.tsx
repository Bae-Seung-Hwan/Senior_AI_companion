import { router, Stack } from 'expo-router';
import { useCallback } from 'react';

import { fetchSeniorReport, fetchSeniorReports } from '@/api/b';
import { Api } from '@/api/config';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { SeniorReportView } from '@/components/SeniorReportView';
import { Txt } from '@/components/Txt';
import { NO_REPORTS, REPORT_GONE, reportDayTitle } from '@/lib/seniorReport';
import { todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

/**
 * R1 하루 요약, 가장 최근 하루 (#30). A가 저녁에 만들어 보내므로 그 전에는 어제 것이 보임.
 * 화면이 나올 때마다 B에서 다시 받음 (그 사이 공유 범위를 바꿨으면 표시가 바로 바뀌게).
 * "공유 범위 바꾸기 >"는 공유 범위 설정 화면(#41)이 생기면 붙입니다.
 */
export default function SeniorLatestReport() {
  const userId = Api.demoSeniorId;
  // 목록과 상세 사이에 가장 최근 요약이 없어졌으면 그다음 것을 엶 ("요약이 없어요"라고 잘못 말하지 않게)
  const load = useCallback(async () => {
    const list = await fetchSeniorReports(userId);
    for (const s of list.slice(0, 3)) {
      const report = await fetchSeniorReport(userId, s.reportId);
      if (report) return { empty: false, report };
    }
    return { empty: list.length === 0, report: null };
  }, [userId]);
  const [state, reload, stale, checking] = useLoad(load);
  const report = state.status === 'ok' ? state.data.report : null;

  return (
    <>
      <Stack.Screen options={{ headerTitle: report ? `${reportDayTitle(report.date, todayIn())} 하루` : '하루 요약' }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' && !report && (
          <>
            <Txt variant="large">{state.data.empty ? NO_REPORTS : REPORT_GONE}</Txt>
            {!state.data.empty && (
              // 최근 요약을 못 열었어도 지난 요약은 있음 (여기서 막히지 않게)
              <LinkButton label="지난 요약 보기" hint="지난 날의 하루 요약을 봅니다" onPress={() => router.push('/senior/reports/past')} />
            )}
            <LinkButton label="홈으로" hint="앞 화면으로 돌아갑니다" onPress={() => router.canGoBack() ? router.back() : router.replace('/senior')} />
          </>
        )}
        {report && (
          <>
            <SeniorReportView report={report} onRetry={stale ? reload : undefined} checking={checking} />
            <LinkButton label="지난 요약 보기" hint="지난 날의 하루 요약을 봅니다" onPress={() => router.push('/senior/reports/past')} />
          </>
        )}
      </Screen>
    </>
  );
}
