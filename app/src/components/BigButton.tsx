import { Pressable, StyleSheet, Text } from 'react-native';

import { Colors, FontSize, MinTouch, Spacing } from '@/constants/theme';

type Props = {
  label: string;
  onPress?: () => void;
  disabled?: boolean;
  /** 화면 읽기 도구가 읽을 설명. 없으면 label */
  hint?: string;
  /** urgent: 빨간 바탕 (위험 경고 화면의 119·보호자 전화) */
  tone?: 'primary' | 'urgent';
};

/** 큰 버튼 (#5). 높이 64 이상, 글자 26, 누르면 색이 바뀌어 눌린 것을 알 수 있음 */
export function BigButton({ label, onPress, disabled = false, hint, tone = 'primary' }: Props) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        tone === 'urgent' && styles.urgent,
        pressed && styles.pressed,
        disabled && styles.disabled,
      ]}
    >
      <Text style={styles.label} maxFontSizeMultiplier={1.6}>
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: {
    minHeight: MinTouch,
    borderRadius: 16,
    backgroundColor: Colors.primary,
    paddingHorizontal: Spacing.large,
    paddingVertical: Spacing.medium,
    alignItems: 'center',
    justifyContent: 'center',
  },
  urgent: { backgroundColor: Colors.urgent },
  pressed: { opacity: 0.8 },
  disabled: { backgroundColor: Colors.border },
  label: { color: Colors.onPrimary, fontSize: FontSize.large, fontWeight: '700', textAlign: 'center' },
});
