import { router, Stack } from 'expo-router';
import { useCallback } from 'react';

import { fetchProfile, saveProfile, type ProfileFields } from '@/api/b';
import { Api } from '@/api/config';
import { SAVE_FAILED } from '@/app/senior/(tabs)/profile';
import { LoadFailed, Loading } from '@/components/LoadState';
import { ProfileForm } from '@/components/ProfileForm';
import { Screen } from '@/components/Screen';
import { useLoad } from '@/lib/useLoad';

/**
 * 내 동네 정하기 (#55). 내 정보와 같은 칸을 쓰고, 저장하면 열었던 화면(동네 모임)으로 돌아감.
 * 내 정보 탭을 열면 탭 화면이 한 벌 더 쌓여서 뒤로 가도 모임으로 못 돌아오기 때문에 따로 둠
 */
export default function RegionScreen() {
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchProfile(userId), [userId]);
  const [state, reload] = useLoad(load);

  const save = async (fields: ProfileFields) => {
    try {
      await saveProfile(userId, fields);
    } catch {
      throw new Error(SAVE_FAILED);
    }
    router.back();
  };

  return (
    <>
      <Stack.Screen options={{ title: '내 동네 정하기' }} />
      <Screen keyboardShouldPersistTaps="handled">
        {state.status === 'loading' && <Loading />}
        {state.status === 'error' && <LoadFailed onRetry={reload} />}
        {state.status === 'ok' && <ProfileForm initial={state.data} submitLabel="저장하기" onSubmit={save} />}
      </Screen>
    </>
  );
}
