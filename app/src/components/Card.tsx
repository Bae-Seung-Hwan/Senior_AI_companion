import type { ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { Colors, Spacing } from '@/constants/theme';

type Props = {
  children: ReactNode;
  tone?: 'normal' | 'urgent';
  /** 있으면 카드 전체를 눌러 상세로 감 (G1 알림 배너·요약 카드) */
  onPress?: () => void;
  /** 누를 수 있는 카드를 화면 읽기 도구가 읽을 말 */
  label?: string;
};

/** 할 일 한 줄, 요약 한 개 같은 묶음. tone="urgent"는 긴급 알림 배너 */
export function Card({ children, tone = 'normal', onPress, label }: Props) {
  const style = [styles.card, tone === 'urgent' && styles.urgent];
  if (!onPress) return <View style={style}>{children}</View>;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={({ pressed }) => [...style, pressed && styles.pressed]}
    >
      {children}
    </Pressable>
  );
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
  pressed: { opacity: 0.7 },
});
