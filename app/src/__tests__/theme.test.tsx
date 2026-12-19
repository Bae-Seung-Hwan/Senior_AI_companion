import { render, screen } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { ProfileForm } from '@/components/ProfileForm';
import { Colors } from '@/constants/theme';

jest.mock('@/api/b', () => ({ searchRegions: jest.fn() }));

/** WCAG 2 대비비 */
function contrast(a: string, b: string): number {
  const lum = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

test('입력 칸 테두리는 흰 카드·회색 바탕 모두와 3:1 이상 (WCAG 1.4.11)', () => {
  expect(contrast(Colors.inputBorder, Colors.card)).toBeGreaterThanOrEqual(3);
  expect(contrast(Colors.inputBorder, Colors.background)).toBeGreaterThanOrEqual(3);
});

test('입력 칸은 장식용 선 색이 아니라 입력 칸 테두리 색을 씀', async () => {
  await render(<ProfileForm submitLabel="가입하기" onSubmit={jest.fn()} />);
  expect(StyleSheet.flatten(screen.getByLabelText('성함').props.style).borderColor).toBe(Colors.inputBorder);
});
