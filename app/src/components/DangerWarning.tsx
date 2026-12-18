import { StyleSheet, Text, View } from 'react-native';

import type { SafetyChoice, Warning } from '@/api/companion';
import { BigButton } from '@/components/BigButton';
import { Icon } from '@/components/Icon';
import { Txt } from '@/components/Txt';
import { Colors, FontSize, KeepAll, Radius, Spacing } from '@/constants/theme';
import { CHOICE_CALL, CHOICE_LABEL, WARNING_TITLE } from '@/lib/talk';

type Props = {
  warning: Warning;
  /** A의 경고 말 (소리로도 읽음) */
  said: string | null;
  disabled: boolean;
  onChoose: (choice: SafetyChoice) => void;
};

/** 빨간 알약 글자. 색만으로 구분하지 않게 글자·아이콘도 함께 */
const PILL: Record<Warning['type'], string> = { fraud: '사기 위험', emergency: '긴급' };

/**
 * 위험 경고 화면 (#27). 사기·응급을 감지하면 대화 화면에 이 카드를 띄우고 화면 머리도 빨갛게 바꿔 한눈에 알아보게 함.
 * 버튼은 A가 정한 순서(안전한 쪽이 앞). 전화를 거는 버튼은 빨간 바탕, "괜찮아요"는 회색
 */
export function DangerWarning({ warning, said, disabled, onChoose }: Props) {
  return (
    <View style={styles.card}>
      <View accessibilityRole="alert" accessibilityLiveRegion="assertive" style={{ gap: Spacing.medium }}>
        <View style={styles.pill}>
          <Icon name="warning" size={26} color={Colors.onUrgent} />
          <Text style={styles.pillText} maxFontSizeMultiplier={1.6}>{PILL[warning.type]}</Text>
        </View>
        <Text style={[styles.title, KeepAll]} maxFontSizeMultiplier={2}>{WARNING_TITLE[warning.type]}</Text>
        {said && <Txt>{said}</Txt>}
      </View>
      <View style={{ gap: Spacing.medium, marginTop: Spacing.small }}>
        {warning.choices.map((choice) => (
          <BigButton
            key={choice}
            label={CHOICE_LABEL[choice]}
            tone={CHOICE_CALL[choice] ? 'urgent' : choice === 'dismissed' ? 'soft' : 'primary'}
            hint={CHOICE_CALL[choice] ? '전화 앱을 엽니다. 통화 버튼을 누르시면 걸립니다' : undefined}
            disabled={disabled}
            onPress={() => onChoose(choice)}
          />
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: Colors.card,
    borderColor: Colors.urgent,
    borderWidth: 3,
    borderRadius: Radius.card,
    padding: Spacing.card,
    gap: Spacing.medium,
  },
  pill: {
    alignSelf: 'flex-start',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: Colors.urgent,
    borderRadius: Radius.chip,
    paddingHorizontal: 16,
    paddingVertical: 6,
  },
  pillText: { color: Colors.onUrgent, fontSize: FontSize.body, fontWeight: '800' },
  title: { color: Colors.urgent, fontSize: FontSize.large + 4, lineHeight: (FontSize.large + 4) * 1.3, fontWeight: '800' },
});
