import { Platform } from 'react-native';

/**
 * 접근성 기본 사양 (#5, README "꼭 지킬 원칙"): 큰 글씨, 큰 버튼, 높은 대비.
 * 디자인 방향 D (앱디자인_시안/tokens.md): 밝은 회색 바탕 + 흰 카드 + 파랑 한 가지, 아래 탭 바.
 * 어르신·보호자 화면 모두 이 값만 씁니다. 글자 크기를 화면마다 따로 정하지 않습니다.
 * 대비비는 WCAG 2 기준, 모두 AA(4.5:1) 이상.
 */

export const Colors = {
  text: '#191F28', // 바탕 15.02:1, 흰 카드 16.56:1
  textSecondary: '#4E5968', // 바탕 6.45:1, 흰 카드 7.11:1
  textTertiary: '#6B7684', // 꺼진 탭 라벨. 흰 탭 바 4.62:1
  background: '#F2F4F6',
  card: '#FFFFFF',
  border: '#E5E8EB', // 탭 바 윗선, 카드 안 구분선 (장식용, 글자 없음). 입력 칸에는 쓰지 않음
  inputBorder: '#7E8794', // 입력 칸 테두리 (WCAG 1.4.11 3:1 이상). 흰 바탕 3.63:1, 회색 바탕 3.30:1
  primary: '#1B64DA', // 흰 글자 5.41:1, 흰 바탕 위 파랑 글자 5.41:1, 회색 바탕 위 4.91:1
  onPrimary: '#FFFFFF',
  primarySoft: '#E8F3FF', // 칩·아이콘 바탕. 파랑 글자 4.82:1
  soft: '#F2F4F6', // 보조 버튼(아니요·괜찮아요·다시 듣기) 바탕. 검정 글자 15.02:1
  ok: '#0B7A55', // 완료 표시. 흰 바탕 5.34:1
  okSoft: '#E5F7EF', // 연초록 위 초록 글자 4.81:1
  urgent: '#B3261E', // 경고 머리·테두리·알약. 흰 글자 6.54:1
  onUrgent: '#FFFFFF',
  urgentSoft: '#FFEEEE', // 보호자 사기 의심 카드 바탕. 빨강 글자 5.83:1
  disabled: '#B0B8C1', // 누를 수 없는 버튼 바탕. 검정 글자 8.26:1
} as const;

/** 글자 크기 (pt). 본문 22 이상: 기획서 "큰 글씨". tab은 탭 라벨(굵게)만 */
export const FontSize = {
  tab: 18,
  body: 22,
  button: 24,
  large: 26,
  title: 32,
  number: 40,
} as const;

/** 누를 수 있는 것의 최소 높이. 손이 떨려도 누르기 쉽게 (플랫폼 권장 44~48보다 크게) */
export const MinTouch = 64;

export const Spacing = {
  small: 8,
  medium: 14,
  large: 20,
  card: 22,
} as const;

export const Radius = {
  card: 24,
  button: 16,
  bubble: 22,
  sheet: 28,
  chip: 999,
} as const;

/** 카드는 그림자 없음. 가운데 마이크만 살짝 띄움 */
export const MicShadow = {
  shadowColor: Colors.primary,
  shadowOpacity: 0.3,
  shadowRadius: 16,
  shadowOffset: { width: 0, height: 6 },
  elevation: 6,
} as const;

/**
 * 한국어를 낱말 단위로 줄바꿈 (끝 글자 하나만 다음 줄로 넘어가지 않게).
 * shortcut: CSS word-break라 웹에서만 듣고 RN 네이티브에는 같은 설정이 없음, 실기기에서 어색하면 문장을 짧게 고침
 */
export const KeepAll = (Platform.OS === 'web' ? { wordBreak: 'keep-all' } : {}) as object;
