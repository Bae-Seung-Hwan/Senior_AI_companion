import { Pressable, StyleSheet, Text } from 'react-native';

import { Colors, FontSize, MinTouch } from '@/constants/theme';

type Props = {
  /** 끝에 " >"를 붙여 보여 줌 ("시간 정하기 >") */
  label: string;
  onPress: () => void;
  hint?: string;
};

/** 다른 화면으로 가는 작은 버튼 ("시간 정하기 >", "손으로 추가하기 >"). 글자만 있어도 누르는 자리는 64 이상 */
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
        {label} {'>'}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  link: { minHeight: MinTouch, justifyContent: 'center' },
  pressed: { opacity: 0.6 },
  label: { color: Colors.primary, fontSize: FontSize.large, fontWeight: '700', textDecorationLine: 'underline' },
});
