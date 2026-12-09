import { Stack, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useRef } from 'react';
import { View } from 'react-native';

import { fetchGuardianReport, fetchGuardianSenior, markReportOpened, type GuardianReport } from '@/api/b';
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
 * B `GET /guardian/reports/{id}`가 공유 범위를 적용해서 줌. 공유하지 않은 항목은 칸 자체가 없음.
 * 화면이 보이는 동안 받아 오면 열어 본 기록을 남김 (`POST …/opened`, 방해 금지로 미룬 푸시 취소).
 * 받아 오는 사이에 화면을 떠났으면 남기지 않음. 기록이 실패해도 화면은 그대로
 * 전화 번호는 `GET /guardian/seniors`에서 따로 받음 (푸시로 바로 열었을 때도). 못 받아도 요약은 보이고, 버튼은 안내
 */
export default function GuardianReportScreen() {
  const { id: raw } = useLocalSearchParams<{ id: string | string[] }>();
  // 같은 이름 파라미터가 겹치면 배열로 올 수 있음
  const id = Array.isArray(raw) ? raw[0] : raw;
  const focused = useRef(false);
  const load = useCallback(() => fetchGuardianReport(Api.demoGuardianId, id ?? ''), [id]);
  const onLoaded = useCallback(
    (r: GuardianReport | null) => {
      if (r && r.reportId === id && focused.current) markReportOpened(Api.demoGuardianId, r.reportId).catch(() => {});
    },
    [id],
  );
  const [state, reload] = useLoad(load, onLoaded);
  const loadSenior = useCallback(() => fetchGuardianSenior(Api.demoGuardianId, Api.demoSeniorId), []);
  const [senior] = useLoad(loadSenior);
  const phone = senior.status === 'ok' ? (senior.data?.phone ?? null) : null;
  useFocusEffect(
    useCallback(() => {
      focused.current = true;
      return () => {
        focused.current = false;
      };
    }, []),
  );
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
            <CallButton label="어르신께 전화" number={phone} hint="휴대폰 전화 앱을 엽니다" />
          </>
        )}
      </Screen>
    </>
  );
}
