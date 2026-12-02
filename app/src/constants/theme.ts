/**
 * 접근성 기본 사양 (#5, README "꼭 지킬 원칙"): 큰 글씨, 큰 버튼, 높은 대비.
 * 어르신·보호자 화면 모두 이 값만 씁니다. 글자 크기를 화면마다 따로 정하지 않습니다.
 */

export const Colors = {
  text: '#111111',
  textSecondary: '#3D3D3D', // 흰 바탕 대비 10:1 이상
  background: '#FFFFFF',
  card: '#F4F5F7',
  border: '#C9CCD1',
  primary: '#1557B0', // 버튼 바탕. 흰 글자 대비 약 6.9:1 (WCAG AA 이상)
  onPrimary: '#FFFFFF',
  urgent: '#B3261E', // 긴급 알림 테두리·글자. 흰 바탕 대비 약 6.5:1 (WCAG AA 이상)
  onUrgent: '#FFFFFF',
} as const;

/** 글자 크기 (pt). 본문 22 이상: 기획서 "큰 글씨" */
export const FontSize = {
  body: 22,
  large: 26,
  title: 32,
} as const;

/** 누를 수 있는 것의 최소 높이. 손이 떨려도 누르기 쉽게 (플랫폼 권장 44~48보다 크게) */
export const MinTouch = 64;

export const Spacing = {
  small: 8,
  medium: 16,
  large: 24,
} as const;
