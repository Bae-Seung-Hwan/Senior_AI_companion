import { Stack } from 'expo-router';

import { stackOptions } from '@/constants/navigation';

/** 딥링크로 상세 화면이 먼저 열려도 뒤로 가면 탭 화면(홈)으로 오게 */
export const unstable_settings = { anchor: '(tabs)' };

/** 어르신 영역: 아래 탭 바가 있는 화면들 위로 상세·대화 화면이 쌓임 (대화 화면에서는 탭 바가 안 보임) */
export default function SeniorLayout() {
  return (
    <Stack screenOptions={stackOptions}>
      <Stack.Screen name="(tabs)" options={{ headerShown: false, title: '홈' }} />
      <Stack.Screen name="talk" options={{ headerShown: false, title: '말벗과 이야기' }} />
    </Stack>
  );
}
