import { Stack, useLocalSearchParams } from 'expo-router';
import { useCallback } from 'react';
import { View } from 'react-native';

import { fetchGuardianReport } from '@/api/b';
import { Api } from '@/api/config';
import { CallButton } from '@/components/CallButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { reportSections } from '@/lib/guardianReport';
import { dateLabel, todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

/**
 * G3 하루 요약 상세 (#51, 구성안 `docs/screens/guardian.md` G3).
 * 공유 범위를 적용한 모양(mock `guardian_view`)만 씁니다. 공유하지 않은 항목은 칸 자체가 없음.
 */
export default function GuardianReportScreen() {
  const { id: raw } = useLocalSearchParams<{ id: string | string[] }>();
  // 같은 이름 파라미터가 겹치면 배열로 올 수 있음
  const id = Array.isArray(raw) ? raw[0] : raw;
  const load = useCallback(() => fetchGuardianReport(Api.demoSeniorId, id ?? ''), [id]);
  const [state, reload] = useLoad(load);
  const report = state.status === 'ok' ? state.data : null;

  return (
    <>
      {/* 제목 줄에 날짜: "어제", "11월 22일 (일)" */}
      <Stack.Screen options={{ title: report ? `${dateLabel(report.date, todayIn())} 하루 요약` : '하루 요약' }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' && !report && <Txt>이 요약을 찾지 못했어요.</Txt>}
        {report && (
          <>
            <Txt variant="large">{report.brief}</Txt>
            {reportSections(report).map((s) => (
              <View key={s.key} style={{ gap: 4 }}>
                <Txt variant="secondary">{s.title}</Txt>
                {s.lines.map((line) => (
                  <Txt key={line}>{line}</Txt>
                ))}
              </View>
            ))}
            {/* TODO: 어르신 번호는 B 앱 API `GET /guardian/seniors`의 phone (#76). mock엔 없어서 누르면 안내 */}
            <CallButton label="어르신께 전화" number={null} hint="휴대폰 전화 앱을 엽니다" />
          </>
        )}
      </Screen>
    </>
  );
}
