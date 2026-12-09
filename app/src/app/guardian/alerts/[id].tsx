import { Stack, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { AppState } from 'react-native';

import { fetchGuardianAlert, markAlertOpened, type GuardianAlertDetail } from '@/api/b';
import { Api } from '@/api/config';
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
 * 화면이 보일 때마다, 그리고 화면이 보이는 동안 앱이 다시 앞으로 올 때(잠금 해제·앱 전환·같은 알림 푸시)
 * 다시 불러와서 어르신 반응이 바뀌면 다시 그림.
 *
 * "열어 본 기록"(#76)은 **알림을 새로 받아 온 순간**에 남겨 아직 안 보낸 재알림·후속 푸시를 멈춤.
 * - 불러오기가 성공하고 알림이 있을 때만 남김. 실패했거나 없는 알림이면 남기지 않음
 *   (다시 불러오기가 실패해도 `useLoad`는 보이던 내용을 그대로 두므로, 그려진 것만 보고 남기면 안 됨)
 * - **마지막에 시작한 요청의 결과**이고, 지금 경로의 알림일 때만 남김 (`useLoad`의 `onLoaded`).
 *   예전 요청(다른 알림 푸시로 같은 화면이 새 id로 열린 경우, 떠났다 바로 돌아온 경우)이 늦게 와도
 *   엉뚱한 알림의 재알림을 멈추지 않게 (#86 A 재리뷰)
 * - 앱이 앞에 있을 때만 남김. 백그라운드에서 받아 왔으면 보호자가 본 게 아니므로,
 *   앱이 백그라운드에서 다시 앞으로 올 때 다시 불러와서 그때 남김.
 *   푸시로 꺼진 앱을 켠 직후에는 `AppState`가 아직 "unknown"일 수 있어서 앞에 있는 것으로 봄
 * - iOS 제어 센터·알림 센터·Face ID 창처럼 잠깐 "inactive"였다 돌아온 것은 다시 불러오지 않음
 * - 받아 오는 사이에 화면을 떠났으면 남기지 않음 (앱 복귀로 시작한 다시 불러오기도 같이 버림)
 * - 다시 열 때마다 또 남김: 처음 연 뒤 생긴 재알림도 이 화면에서 봤으므로 (#76 "다시 열 때").
 *   여러 번 불러도 처음 연 시각은 그대로
 * - 기록이 실패해도 화면은 그대로. 다음에 다시 불러올 때 또 남김
 */
export default function GuardianAlertScreen() {
  const { id: raw } = useLocalSearchParams<{ id: string | string[] }>();
  // 같은 이름 파라미터가 겹치면 배열로 올 수 있음
  const id = Array.isArray(raw) ? raw[0] : raw;
  const focused = useRef(false);
  const load = useCallback(() => fetchGuardianAlert(Api.demoGuardianId, id ?? ''), [id]);
  const onLoaded = useCallback(
    (alert: GuardianAlertDetail | null) => {
      if (alert && alert.alertId === id && focused.current && inForeground(AppState.currentState)) {
        markAlertOpened(Api.demoGuardianId, alert.alertId).catch(() => {});
      }
    },
    [id],
  );
  const [state, reload] = useLoad(load, onLoaded);
  // 화면이 보이는 동안만: 앱이 백그라운드에서 다시 앞으로 오면 다시 불러옴 (→ 성공하면 위에서 기록)
  useFocusEffect(
    useCallback(() => {
      focused.current = true;
      let prev = AppState.currentState;
      let cancelReload: (() => void) | undefined;
      const sub = AppState.addEventListener('change', (next) => {
        if (prev === 'background' && next === 'active') {
          cancelReload?.();
          cancelReload = reload();
        }
        prev = next;
      });
      return () => {
        focused.current = false;
        sub.remove();
        cancelReload?.(); // 떠난 화면에 늦게 온 결과를 그리지 않게
      };
    }, [reload]),
  );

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

/** 앱이 앞에 있음. 꺼진 앱을 푸시로 켠 직후에는 "unknown"(또는 값 없음)일 수 있어서 앞에 있는 것으로 봄 */
function inForeground(state: string | null | undefined): boolean {
  return state === 'active' || state === 'unknown' || state == null;
}

function AlertDetail({ alert }: { alert: GuardianAlertDetail }) {
  const help = helpLine(alert);
  // "열어 본 기록"은 여기서 남기지 않음: 그려졌다는 건 예전에 받아 온 내용일 수도 있어서,
  // 새로 받아 오기가 성공한 순간에 화면 쪽(`GuardianAlertScreen`의 `load`)에서 남김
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
