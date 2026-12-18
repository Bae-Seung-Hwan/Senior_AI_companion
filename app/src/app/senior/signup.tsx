import { router, Stack } from 'expo-router';

import { signUpSenior } from '@/api/b';
import { ApiError } from '@/api/http';
import { ProfileForm } from '@/components/ProfileForm';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';

export const ALREADY = '이미 가입하신 계정이에요. 내 정보 화면에서 고칠 수 있어요.';
export const SIGNUP_FAILED = '가입하지 못했어요. 잠시 뒤 다시 눌러 주세요.';

/**
 * 어르신 가입 (#39, docs/screens/senior-profile.md P1). 성함만 꼭 적고 나머지는 나중에 내 정보에서 적어도 됨.
 * 로그인 토큰이 붙으면 B가 그 로그인에 계정을 이음. 앱 로그인(#4 앱 쪽)이 생기기 전에는 B dev·mock이 새 user_id를 줌.
 */
export default function SeniorSignup() {
  const submit = async (fields: Parameters<typeof signUpSenior>[0]) => {
    try {
      const made = await signUpSenior(fields);
      router.replace({ pathname: '/senior/profile', params: { user_id: made.userId } });
    } catch (e) {
      throw new Error(e instanceof ApiError && e.code === 'ALREADY_SIGNED_UP' ? ALREADY : SIGNUP_FAILED);
    }
  };
  return (
    <Screen keyboardShouldPersistTaps="handled">
      <Stack.Screen options={{ title: '가입하기' }} />
      <Txt variant="title">반가워요</Txt>
      <Txt>성함만 적으시면 가입돼요. 나머지는 나중에 적어도 돼요.</Txt>
      <ProfileForm submitLabel="가입하기" onSubmit={submit} />
    </Screen>
  );
}
