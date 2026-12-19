import { Colors, FontSize } from '@/constants/theme';

/** 화면 머리: 회색 바탕에 굵은 제목, 뒤로 버튼은 화살표만 */
const header = {
  headerTitleStyle: { fontSize: FontSize.large, fontWeight: '800' as const, color: Colors.text },
  headerTintColor: Colors.text,
  headerStyle: { backgroundColor: Colors.background },
  headerShadowVisible: false,
} as const;

export const stackOptions = {
  ...header,
  headerBackButtonDisplayMode: 'minimal',
  contentStyle: { backgroundColor: Colors.background },
} as const;

export const tabOptions = {
  ...header,
  headerTitleAlign: 'center',
  sceneStyle: { backgroundColor: Colors.background },
} as const;
