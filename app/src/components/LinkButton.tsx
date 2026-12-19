import { Pressable, StyleSheet, Text } from 'react-native';

import { Icon } from '@/components/Icon';
import { Colors, FontSize, MinTouch, Spacing } from '@/constants/theme';

type Props = {
  /** 끝에 ">" 표시를 붙여 보여 줌 ("시간 정하기 >") */
  label: string;
  onPress: () => void;
  hint?: string;
};

/** 다른 화면으로 가는 한 줄 버튼 ("시간 정하기 >", "손으로 추가하기 >"). 글자만 있어도 누르는 자리는 64 이상 */
export function LinkButton({ label, onPress, hint }: Props) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={hint}
      onPress={onPress}
      style={({ pressed }) => [styles.link, pressed && styles.pressed]}
    >
      <Text style={styles.label} maxFontSizeMultiplier={1.6}>
        {label}
      </Text>
      <Icon name="chevron" size={26} color={Colors.textSecondary} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  link: { minHeight: MinTouch, flexDirection: 'row', alignItems: 'center', gap: Spacing.small },
  pressed: { opacity: 0.6 },
  label: { flexShrink: 1, color: Colors.primary, fontSize: FontSize.button, fontWeight: '700' },
});
