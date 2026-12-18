import type { BottomTabBarProps } from 'expo-router/tabs';
import { Fragment } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Icon, type IconName } from '@/components/Icon';
import { Colors, FontSize, MicShadow, Spacing } from '@/constants/theme';

type Props = BottomTabBarProps & {
  /** 탭 이름(route name) → 아이콘 */
  icons: Record<string, IconName>;
  /** 있으면 가운데(앞 탭 절반 뒤)에 크게 튀어나온 마이크 버튼. 누르면 말벗 대화 화면 */
  onMic?: () => void;
};

/**
 * 아래 탭 바 (디자인 방향 D). 지금 탭만 파랑 아이콘·굵은 검정 글자, 나머지는 회색.
 * 가운데 마이크 아래 "말벗" 글자는 꺼진 탭과 같은 회색 (탭이 아니라 대화 화면을 여는 버튼이라서).
 */
export function TabBar({ state, descriptors, emitter, navigateToTab, insets, icons, onMic }: Props) {
  const micAt = Math.ceil(state.routes.length / 2);
  return (
    <View role="tablist" style={[styles.bar, { paddingBottom: Math.max(insets.bottom, Spacing.small) }]}>
      {state.routes.map((route, index) => {
        const focused = index === state.index;
        const label = descriptors[route.key].options.title ?? route.name;
        const onPress = () => {
          const event = emitter.emit({ type: 'tabPress', target: route.key, canPreventDefault: true });
          if (!focused && !event.defaultPrevented) navigateToTab(route.key);
        };
        return (
          <Fragment key={route.key}>
            {onMic && index === micAt && <MicTab onPress={onMic} />}
            <Pressable
              role="tab"
              accessibilityRole="tab"
              accessibilityLabel={label}
              accessibilityState={{ selected: focused }}
              onPress={onPress}
              style={({ pressed }) => [styles.tab, pressed && styles.pressed]}
            >
              <Icon name={icons[route.name] ?? 'home'} size={32} color={focused ? Colors.primary : Colors.textTertiary} />
              <Text
                style={[styles.label, focused && styles.focusedLabel]}
                numberOfLines={2}
                maxFontSizeMultiplier={1.3}
              >
                {label}
              </Text>
            </Pressable>
          </Fragment>
        );
      })}
    </View>
  );
}

function MicTab({ onPress }: { onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="말벗과 이야기하기"
      accessibilityHint="말로 이야기하는 화면을 엽니다"
      onPress={onPress}
      style={({ pressed }) => [styles.tab, pressed && styles.pressed]}
    >
      <View style={styles.mic}>
        <Icon name="mic" size={44} color={Colors.onPrimary} />
      </View>
      <Text style={styles.label} maxFontSizeMultiplier={1.3}>
        말벗
      </Text>
    </Pressable>
  );
}

const MIC = 84;

const styles = StyleSheet.create({
  bar: {
    flexDirection: 'row',
    backgroundColor: Colors.card,
    borderTopWidth: 1,
    borderTopColor: Colors.border,
    paddingTop: Spacing.small,
  },
  tab: { flex: 1, minHeight: 72, alignItems: 'center', justifyContent: 'flex-end', gap: 4 },
  pressed: { opacity: 0.6 },
  label: { fontSize: FontSize.tab, fontWeight: '600', color: Colors.textTertiary, textAlign: 'center' },
  focusedLabel: { color: Colors.text, fontWeight: '800' },
  mic: {
    width: MIC,
    height: MIC,
    borderRadius: MIC / 2,
    marginTop: -44,
    backgroundColor: Colors.primary,
    borderWidth: 5,
    borderColor: Colors.card,
    alignItems: 'center',
    justifyContent: 'center',
    ...MicShadow,
  },
});
