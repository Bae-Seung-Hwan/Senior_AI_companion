import type { ReactNode } from 'react';
import { ScrollView, StyleSheet, type ScrollViewProps } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Colors, Spacing } from '@/constants/theme';

/** 모든 화면의 바탕: 밝은 회색 바탕, 넉넉한 여백, 세로 스크롤 */
export function Screen({ children, keyboardShouldPersistTaps, top = false }: {
  children: ReactNode;
  keyboardShouldPersistTaps?: ScrollViewProps['keyboardShouldPersistTaps'];
  /** 머리(제목 줄) 없는 화면: 상태 표시줄만큼 위를 비움 (탭 홈) */
  top?: boolean;
}) {
  return (
    <SafeAreaView style={styles.safe} edges={top ? ['top', 'left', 'right'] : ['bottom', 'left', 'right']}>
      <ScrollView contentContainerStyle={[styles.content, top && styles.topContent]} keyboardShouldPersistTaps={keyboardShouldPersistTaps}>
        {children}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: Colors.background },
  // 아래 여백: 탭 바 가운데 마이크가 위로 튀어나와도 마지막 카드를 가리지 않게
  content: { padding: Spacing.large, paddingBottom: 56, gap: Spacing.medium },
  topContent: { paddingTop: Spacing.large + Spacing.medium },
});
