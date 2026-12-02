import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { Colors, Spacing } from '@/constants/theme';

/** 할 일 한 줄, 요약 한 개 같은 묶음. tone="urgent"는 긴급 알림 배너 */
export function Card({ children, tone = 'normal' }: { children: ReactNode; tone?: 'normal' | 'urgent' }) {
  return <View style={[styles.card, tone === 'urgent' && styles.urgent]}>{children}</View>;
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: Colors.card,
    borderColor: Colors.border,
    borderWidth: 1,
    borderRadius: 16,
    padding: Spacing.large,
    gap: Spacing.small,
  },
  urgent: { backgroundColor: '#FDECEA', borderColor: Colors.urgent, borderWidth: 2 },
});
