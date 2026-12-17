import { Stack, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';

import { fetchProfile, saveProfile, type Profile, type ProfileFields } from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { defaultCall, ProfileForm } from '@/components/ProfileForm';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { firstParam } from '@/lib/params';
import { useLoad } from '@/lib/useLoad';

export const SAVE_FAILED = '고치지 못했어요. 잠시 뒤 다시 눌러 주세요.';

/**
 * 내 정보 (#39, docs/screens/senior-profile.md P2). 성함·부를 호칭·태어난 해·사는 동네를 보고 고침.
 * user_id: 가입 직후에는 가입 화면이 넘겨 줌. 없으면 시연용 사용자 (앱 로그인이 생기면 토큰으로 바뀜)
 */
export default function SeniorProfile() {
  const { user_id: raw } = useLocalSearchParams<{ user_id?: string | string[] }>();
  const userId = firstParam(raw) || Api.demoSeniorId;
  const load = useCallback(() => fetchProfile(userId), [userId]);
  const [saved, setSaved] = useState<Profile | null>(null);
  const onLoaded = useCallback(() => setSaved(null), []);
  const [state, reload] = useLoad(load, onLoaded);
  const [editing, setEditing] = useState(false);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;
  const p = saved ?? state.data;

  const save = async (fields: ProfileFields) => {
    try {
      setSaved(await saveProfile(userId, fields));
      setEditing(false);
    } catch {
      throw new Error(SAVE_FAILED);
    }
  };

  return (
    <Screen keyboardShouldPersistTaps="handled">
      <Stack.Screen options={{ title: '내 정보' }} />
      {editing ? (
        <>
          <ProfileForm initial={p} submitLabel="저장하기" onSubmit={save} />
          <BigButton label="그만 고치기" hint="고친 것을 버리고 돌아갑니다" onPress={() => setEditing(false)} />
        </>
      ) : (
        <>
          <Card>
            <Txt variant="large">{`성함: ${p.name}`}</Txt>
            <Txt variant="large">{`부르는 말: ${p.displayName ?? defaultCall(p.name)}`}</Txt>
            <Txt variant="large">{`태어난 해: ${p.birthYear ? `${p.birthYear}년` : '안 적음'}`}</Txt>
            <Txt variant="large">{`사는 동네: ${p.regionName ?? '안 정함'}`}</Txt>
          </Card>
          <BigButton label="고치기" hint="성함·부르는 말·태어난 해·동네를 고칩니다" onPress={() => setEditing(true)} />
        </>
      )}
    </Screen>
  );
}
