import { Pressable, StyleSheet, Text } from 'react-native';

import { Colors, FontSize, MinTouch, Radius, Spacing } from '@/constants/theme';

type Props = {
  label: string;
  onPress: () => void;
  /** 고른 것: 색을 채우고 앞에 ✔ (색만으로 구분하지 않게) */
  selected?: boolean;
  /** 화면 읽기 도구가 읽을 이름. 글자가 짧을 때 ("3" → "3시"). 없으면 label */
  spokenLabel?: string;
  hint?: string;
};

/** T3에서 고르는 큰 버튼 (오늘·내일, 아침·점심, 요일 …). 한 화면에 여러 개를 두어 테두리만 있는 모양 */
export function OptionButton({ label, onPress, selected = false, spokenLabel, hint }: Props) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={spokenLabel ?? label}
      accessibilityHint={hint}
      accessibilityState={{ selected }}
      onPress={onPress}
      style={({ pressed }) => [styles.button, selected && styles.selected, pressed && styles.pressed]}
    >
      <Text style={[styles.label, selected && styles.selectedLabel]} maxFontSizeMultiplier={1.6}>
        {selected ? `✔ ${label}` : label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: {
    minHeight: MinTouch,
    minWidth: MinTouch,
    borderRadius: Radius.button,
    borderWidth: 2,
    borderColor: Colors.primary,
    backgroundColor: Colors.card,
    paddingHorizontal: Spacing.medium,
    paddingVertical: Spacing.small,
    alignItems: 'center',
    justifyContent: 'center',
  },
  selected: { backgroundColor: Colors.primary },
  pressed: { opacity: 0.7 },
  label: { color: Colors.primary, fontSize: FontSize.button, fontWeight: '700', textAlign: 'center' },
  selectedLabel: { color: Colors.onPrimary },
});
