import { Linking } from 'react-native';

/** 앱이 직접 전화를 거는 게 아니라 휴대폰 전화 앱을 번호와 함께 엽니다 (#76 G5 "전화 버튼과 어르신 번호") */
export function telUrl(number: string): string | null {
  const digits = number.replace(/[^\d+]/g, '');
  return digits ? `tel:${digits}` : null;
}

export const NO_SENIOR_PHONE = '어르신 번호가 아직 등록되지 않았어요. 휴대폰 연락처에서 전화해 주세요';

/**
 * 전화 앱 열기. 열었으면 null, 못 열었으면 화면에 띄울 안내.
 * 어르신 번호가 없어도 버튼은 그대로 두고(급할 때 배치가 바뀌지 않게) 누르면 안내만 띄웁니다.
 */
export async function openDialer(number: string | null): Promise<string | null> {
  const url = number ? telUrl(number) : null;
  if (!url) return NO_SENIOR_PHONE;
  try {
    await Linking.openURL(url);
    return null;
  } catch {
    return `전화 앱을 열지 못했어요. 휴대폰에서 ${number}에 직접 전화해 주세요`;
  }
}
