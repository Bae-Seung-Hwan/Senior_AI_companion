import type { ReactNode } from 'react';
import { StyleSheet, Text } from 'react-native';

import { Colors, FontSize } from '@/constants/theme';

type Variant = 'body' | 'large' | 'title' | 'secondary';

/** 글자는 모두 이 컴포넌트로. 기기 글자 크기 설정을 따르되 너무 커져 화면이 깨지지 않게 2배까지 */
export function Txt({ children, variant = 'body' }: { children: ReactNode; variant?: Variant }) {
  return (
    <Text style={styles[variant]} maxFontSizeMultiplier={2}>
      {children}
    </Text>
  );
}

const styles = StyleSheet.create({
  body: { fontSize: FontSize.body, lineHeight: FontSize.body * 1.45, color: Colors.text },
  secondary: { fontSize: FontSize.body, lineHeight: FontSize.body * 1.45, color: Colors.textSecondary },
  large: { fontSize: FontSize.large, lineHeight: FontSize.large * 1.4, color: Colors.text, fontWeight: '600' },
  title: { fontSize: FontSize.title, lineHeight: FontSize.title * 1.3, color: Colors.text, fontWeight: '700' },
});
