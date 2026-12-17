import { Stack } from 'expo-router';
import { useCallback, useRef, useState } from 'react';

import { fetchSharing, setSharing, type Sharing, type SharingItem } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { useLoad } from '@/lib/useLoad';

/** 항목 이름과 설명 (docs/screens/senior-sharing.md) */
export const SHARING_ITEMS: { item: SharingItem; name: string; about: string }[] = [
  { item: 'share_schedule', name: '일정', about: '병원·약속·약 드신 것' },
  { item: 'share_health', name: '건강', about: '아프다고 하신 곳, 몸 상태' },
  { item: 'share_mood', name: '기분', about: '그날 어떤 기분이셨는지' },
  { item: 'emergency_alert', name: '긴급할 때 하신 말씀', about: '위험할 때 보호자 알림에 그 말씀을 함께 보냄' },
];

export const SAVE_FAILED = '바꾸지 못했어요. 잠시 뒤 다시 눌러 주세요.';

/**
 * 공유 범위 설정 (#41). 어르신 본인만 바꿈. 처음에는 모두 꺼짐.
 * 끄면 보호자 하루 요약에서 바로 빠짐 (지난 요약 포함). 누를 때마다 B가 이력을 남김.
 */
export default function SeniorSharing() {
  const userId = Api.demoSeniorId;
  const pendingSave = useRef<Promise<Sharing> | null>(null);
  const load = useCallback(async () => {
    // A focus refresh can start while the update is still in flight.
    await pendingSave.current?.catch(() => {});
    return fetchSharing(userId);
  }, [userId]);
  const [saved, setSaved] = useState<Sharing | null>(null);
  const onLoaded = useCallback(() => setSaved(null), []);
  const [state, reload, stale, checking] = useLoad(load, onLoaded);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;
  if (checking) return <Screen><Loading /></Screen>;
  if (stale) return <Screen><LoadFailed onRetry={reload} /></Screen>;
  const now = saved ?? state.data;

  const toggle = async (item: SharingItem) => {
    if (pendingSave.current) return;
    setBusy(true);
    setFailed(false);
    try {
      pendingSave.current = setSharing(userId, item, !now[item]);
      setSaved(await pendingSave.current);
    } catch {
      setFailed(true);
    } finally {
      pendingSave.current = null;
      setBusy(false);
    }
  };

  return (
    <Screen>
      <Stack.Screen options={{ title: '보호자에게 보여 줄 것' }} />
      <Txt variant="large">켠 것만 보호자에게 보여요</Txt>
      {SHARING_ITEMS.map(({ item, name, about }) => (
        <Card key={item}>
          <Txt variant="large">{`${name}: ${now[item] ? '보여 줌' : '안 보여 줌'}`}</Txt>
          <Txt variant="secondary">{about}</Txt>
          <BigButton
            label={now[item] ? '끄기' : '켜기'}
            hint={`${name}, 지금 ${now[item] ? '보여 주는 중' : '안 보여 주는 중'}. 누르면 ${now[item] ? '끕니다' : '켭니다'}`}
            disabled={busy}
            onPress={() => void toggle(item)}
          />
        </Card>
      ))}
      {failed && <Txt>{SAVE_FAILED}</Txt>}
    </Screen>
  );
}
