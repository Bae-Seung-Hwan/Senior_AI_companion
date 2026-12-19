import { router, Tabs } from 'expo-router';

import { TabBar } from '@/components/TabBar';
import { tabOptions } from '@/constants/navigation';

/** 어르신 탭: 홈 · 할 일 · [말벗 마이크] · 하루 요약 · 내 정보 */
export default function SeniorTabs() {
  return (
    <Tabs
      screenOptions={tabOptions}
      tabBar={(props) => (
        <TabBar
          {...props}
          icons={{ index: 'home', todos: 'todos', reports: 'report', profile: 'person' }}
          onMic={() => router.push('/senior/talk')}
        />
      )}
    >
      <Tabs.Screen name="index" options={{ title: '홈', headerShown: false }} />
      <Tabs.Screen name="todos" options={{ title: '할 일', headerTitle: '오늘 할 일' }} />
      <Tabs.Screen name="reports" options={{ title: '하루 요약' }} />
      <Tabs.Screen name="profile" options={{ title: '내 정보' }} />
    </Tabs>
  );
}
