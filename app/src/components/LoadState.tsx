import { ActivityIndicator, View } from 'react-native';

import { BigButton } from '@/components/BigButton';
import { Txt } from '@/components/Txt';
import { Colors } from '@/constants/theme';

/** 불러오는 중 / 실패 / 비어 있음을 화면마다 같은 말로 */
export function Loading() {
  return (
    <View accessibilityLabel="불러오는 중" style={{ paddingVertical: 24 }}>
      <ActivityIndicator size="large" color={Colors.primary} />
    </View>
  );
}

export function LoadFailed({ onRetry }: { onRetry: () => void }) {
  return (
    <View style={{ gap: 16 }}>
      <Txt>지금은 불러오지 못했어요. 잠시 뒤에 다시 해 주세요.</Txt>
      <BigButton label="다시 불러오기" onPress={onRetry} />
    </View>
  );
}
