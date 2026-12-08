import { View } from 'react-native';

import type { SafetyChoice, Warning } from '@/api/companion';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { Txt } from '@/components/Txt';
import { Spacing } from '@/constants/theme';
import { CHOICE_CALL, CHOICE_LABEL, WARNING_TITLE } from '@/lib/talk';

type Props = {
  warning: Warning;
  /** A의 경고 말 (소리로도 읽음) */
  said: string | null;
  disabled: boolean;
  onChoose: (choice: SafetyChoice) => void;
};

/**
 * 위험 경고 화면 (#27). 사기·응급을 감지하면 대화 화면 맨 위를 이것으로 바꿔 한눈에 알아보게 함.
 * 버튼은 A가 정한 순서(안전한 쪽이 앞). 전화를 거는 버튼은 빨간 바탕
 */
export function DangerWarning({ warning, said, disabled, onChoose }: Props) {
  return (
    <Card tone="urgent">
      <View accessibilityRole="alert" accessibilityLiveRegion="assertive" style={{ gap: Spacing.small }}>
        <Txt variant="title">{WARNING_TITLE[warning.type]}</Txt>
        {said && <Txt variant="large">{said}</Txt>}
      </View>
      <View style={{ gap: Spacing.medium, marginTop: Spacing.small }}>
        {warning.choices.map((choice) => (
          <BigButton
            key={choice}
            label={CHOICE_LABEL[choice]}
            tone={CHOICE_CALL[choice] ? 'urgent' : 'primary'}
            hint={CHOICE_CALL[choice] ? '전화 앱을 엽니다. 통화 버튼을 누르시면 걸립니다' : undefined}
            disabled={disabled}
            onPress={() => onChoose(choice)}
          />
        ))}
      </View>
    </Card>
  );
}
