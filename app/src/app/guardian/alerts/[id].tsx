import { Stack, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';

import { fetchGuardianAlert, type GuardianAlertDetail } from '@/api/b';
import { BigButton } from '@/components/BigButton';
import { CallButton } from '@/components/CallButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { alertHeading, evidenceMode, guidance, helpLine, responseText } from '@/lib/guardianAlert';
import { todayIn } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

/**
 * G5 긴급 알림 상세 (#51, 구성안 `docs/screens/guardian.md` G5).
 * 긴급 푸시·G1 배너에서 바로 열리는 화면. 급할 때 보는 화면이라 가장 크게, 가장 단순하게.
 * 화면이 보일 때마다 다시 불러와서 어르신 반응이 바뀌면 다시 그림.
 */
export default function GuardianAlertScreen() {
  const { id: raw } = useLocalSearchParams<{ id: string | string[] }>();
  // 같은 이름 파라미터가 겹치면 배열로 올 수 있음
  const id = Array.isArray(raw) ? raw[0] : raw;
  const load = useCallback(() => fetchGuardianAlert(id ?? ''), [id]);
  const [state, reload] = useLoad(load);

  return (
    <>
      <Stack.Screen options={{ title: '긴급 알림' }} />
      <Screen>
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' &&
          (state.data ? <AlertDetail alert={state.data} /> : <Txt>이 알림을 찾지 못했어요.</Txt>)}
      </Screen>
    </>
  );
}

function AlertDetail({ alert }: { alert: GuardianAlertDetail }) {
  const help = helpLine(alert);
  return (
    <>
      <Card tone="urgent">
        <Txt variant="large">{alertHeading(alert, todayIn())}</Txt>
        <Txt variant="title">{alert.reason}</Txt>
      </Card>

      <Txt variant="secondary">어르신 반응</Txt>
      <Txt variant="large">{responseText(alert)}</Txt>

      <Evidence alert={alert} />

      {guidance(alert).map((line) => (
        <Txt key={line}>{line}</Txt>
      ))}

      <CallButton label="어르신께 전화" number={alert.phone} hint="휴대폰 전화 앱을 엽니다" />
      <CallButton label={help.label} number={help.number} hint="휴대폰 전화 앱을 엽니다" />
    </>
  );
}

/** 어르신이 하신 말. 동의를 켜지 않았으면 칸 자체가 없음, 마음이 힘든 일이면 한 번 더 눌러야 보임 */
function Evidence({ alert }: { alert: GuardianAlertDetail }) {
  const mode = evidenceMode(alert);
  const [open, setOpen] = useState(false);
  if (mode === 'none') return null;
  if (mode === 'collapsed' && !open) {
    return <BigButton label="어르신이 하신 말 보기" onPress={() => setOpen(true)} />;
  }
  return (
    <>
      <Txt variant="secondary">어르신이 하신 말</Txt>
      <Txt>“{alert.evidenceText}”</Txt>
    </>
  );
}
