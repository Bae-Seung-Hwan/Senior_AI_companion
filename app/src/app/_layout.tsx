import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';

import { Colors, FontSize } from '@/constants/theme';
import { ensureNotificationChannels } from '@/notifications/channels';
import { useGuardianPushNavigation } from '@/notifications/guardianPush';

export default function RootLayout() {
  useGuardianPushNavigation();
  useEffect(() => {
    ensureNotificationChannels().catch(() => {
      // 채널을 못 만들어도 앱은 씀. 알림 권한 안내 화면(#51 G6)에서 다시 확인
    });
  }, []);

  return (
    <>
      <StatusBar style="dark" />
      <Stack
        screenOptions={{
          headerTitleStyle: { fontSize: FontSize.large, fontWeight: '700' },
          headerTintColor: Colors.text,
          headerStyle: { backgroundColor: Colors.background },
          headerBackButtonDisplayMode: 'minimal',
          contentStyle: { backgroundColor: Colors.background },
        }}
      >
        <Stack.Screen name="index" options={{ title: '시니어 AI 동반자' }} />
        <Stack.Screen name="senior/index" options={{ title: '오늘 할 일' }} />
        <Stack.Screen name="senior/talk" options={{ title: '말벗과 이야기' }} />
        <Stack.Screen name="guardian/index" options={{ title: '보호자 홈' }} />
      </Stack>
    </>
  );
}
