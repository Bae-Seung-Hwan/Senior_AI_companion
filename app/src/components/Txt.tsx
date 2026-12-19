import type { ReactNode } from 'react';
import { StyleSheet, Text } from 'react-native';

import { Colors, FontSize, KeepAll } from '@/constants/theme';

/** number: 큰 숫자("오후 6시", 파랑). ok: 끝낸 일 (초록) */
type Variant = 'body' | 'large' | 'title' | 'secondary' | 'number' | 'ok';

/** 글자는 모두 이 컴포넌트로. 기기 글자 크기 설정을 따르되 너무 커져 화면이 깨지지 않게 2배까지 */
export function Txt({ children, variant = 'body' }: { children: ReactNode; variant?: Variant }) {
  return (
    <Text style={[styles[variant], KeepAll]} maxFontSizeMultiplier={2}>
      {children}
    </Text>
  );
}

const styles = StyleSheet.create({
  body: { fontSize: FontSize.body, lineHeight: FontSize.body * 1.45, color: Colors.text },
  secondary: { fontSize: FontSize.body, lineHeight: FontSize.body * 1.45, color: Colors.textSecondary },
  ok: { fontSize: FontSize.body, lineHeight: FontSize.body * 1.45, color: Colors.ok, fontWeight: '600' },
  large: { fontSize: FontSize.large, lineHeight: FontSize.large * 1.4, color: Colors.text, fontWeight: '700' },
  title: { fontSize: FontSize.title, lineHeight: FontSize.title * 1.3, color: Colors.text, fontWeight: '800' },
  number: { fontSize: FontSize.number, lineHeight: FontSize.number * 1.25, color: Colors.primary, fontWeight: '800' },
});
