import { Stack } from 'expo-router';

import { stackOptions } from '@/constants/navigation';

/** 푸시 알림으로 알림·요약 상세가 먼저 열려도 뒤로 가면 보호자 홈으로 오게 */
export const unstable_settings = { anchor: '(tabs)' };

export default function GuardianLayout() {
  return (
    <Stack screenOptions={stackOptions}>
      <Stack.Screen name="(tabs)" options={{ headerShown: false, title: '보호자 홈' }} />
    </Stack>
  );
}
