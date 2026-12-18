import { Tabs } from 'expo-router';

import { TabBar } from '@/components/TabBar';
import { tabOptions } from '@/constants/navigation';

/** 보호자 탭: 홈 · 알림 기록 · 지난 요약 · 설정 (마이크 대신 홈의 "어르신께 전화") */
export default function GuardianTabs() {
  return (
    <Tabs
      screenOptions={tabOptions}
      tabBar={(props) => (
        <TabBar {...props} icons={{ index: 'home', alerts: 'bell', reports: 'report', settings: 'settings' }} />
      )}
    >
      <Tabs.Screen name="index" options={{ title: '홈', headerShown: false }} />
      <Tabs.Screen name="alerts" options={{ title: '알림 기록' }} />
      <Tabs.Screen name="reports" options={{ title: '지난 요약' }} />
      <Tabs.Screen name="settings" options={{ title: '설정' }} />
    </Tabs>
  );
}
