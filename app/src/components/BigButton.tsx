import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Icon, type IconName } from '@/components/Icon';
import { Colors, FontSize, MinTouch, Radius, Spacing } from '@/constants/theme';

type Props = {
  label: string;
  onPress?: () => void;
  disabled?: boolean;
  /** 화면 읽기 도구가 읽을 설명. 없으면 label */
  hint?: string;
  /**
   * primary: 파랑 (기본). urgent: 빨강 (위험 경고의 119·보호자 전화).
   * soft: 회색 바탕 검정 글자 (아니요·괜찮아요 같은 보조 대답)
   */
  tone?: 'primary' | 'urgent' | 'soft';
  /** 글자 앞 아이콘 . 꾸밈이라 화면 읽기 도구는 읽지 않음 */
  icon?: IconName;
};

/** 큰 버튼 (#5). 높이 64 이상, 글자 24, 누르면 색이 바뀌어 눌린 것을 알 수 있음 */
export function BigButton({ label, onPress, disabled = false, hint, tone = 'primary', icon }: Props) {
  const color = tone === 'soft' || disabled ? Colors.text : Colors.onPrimary;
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
        tone === 'soft' && styles.soft,
        pressed && styles.pressed,
        disabled && styles.disabled,
      ]}
    >
      <View style={styles.row}>
        {icon && <Icon name={icon} size={30} color={color} />}
        <Text style={[styles.label, { color }]} maxFontSizeMultiplier={1.6}>
          {label}
        </Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: {
    minHeight: MinTouch,
    borderRadius: Radius.button,
    backgroundColor: Colors.primary,
    paddingHorizontal: Spacing.large,
    paddingVertical: Spacing.large,
    alignItems: 'center',
    justifyContent: 'center',
  },
  urgent: { backgroundColor: Colors.urgent },
  soft: { backgroundColor: Colors.soft },
  pressed: { opacity: 0.8 },
  disabled: { backgroundColor: Colors.disabled },
  row: { flexDirection: 'row', alignItems: 'center', gap: Spacing.small },
  label: { fontSize: FontSize.button, fontWeight: '700', textAlign: 'center', flexShrink: 1 },
});
