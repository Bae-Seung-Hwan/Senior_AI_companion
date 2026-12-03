import { Linking } from 'react-native';

import { NO_SENIOR_PHONE, openDialer, telUrl } from '@/lib/call';

// jest-expo가 Linking.openURL을 이미 가짜로 바꿔 둬서 부른 기록을 테스트마다 지움
beforeEach(() => jest.clearAllMocks());
afterEach(() => jest.restoreAllMocks());

it('telUrl: 숫자와 +만 남김', () => {
  expect(telUrl('010-1234-5678')).toBe('tel:01012345678');
  expect(telUrl('+82 10 1234 5678')).toBe('tel:+821012345678');
  expect(telUrl('119')).toBe('tel:119');
  expect(telUrl(' - ')).toBeNull();
});

it('번호가 있으면 전화 앱을 열고 안내 없음', async () => {
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  await expect(openDialer('112')).resolves.toBeNull();
  expect(open).toHaveBeenCalledWith('tel:112');
});

it('어르신 번호가 없으면 전화 앱을 열지 않고 안내', async () => {
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  await expect(openDialer(null)).resolves.toBe(NO_SENIOR_PHONE);
  await expect(openDialer('')).resolves.toBe(NO_SENIOR_PHONE);
  expect(open).not.toHaveBeenCalled();
  expect(NO_SENIOR_PHONE).toBe('어르신 번호가 아직 등록되지 않았어요. 휴대폰 연락처에서 전화해 주세요');
});

it('전화 앱을 못 열면 번호와 함께 안내', async () => {
  jest.spyOn(Linking, 'openURL').mockRejectedValue(new Error('no handler'));
  await expect(openDialer('010-1234-5678')).resolves.toBe('전화 앱을 열지 못했어요. 휴대폰에서 010-1234-5678에 직접 전화해 주세요');
});
