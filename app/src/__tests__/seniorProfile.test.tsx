import { fireEvent, render, screen } from '@testing-library/react-native';

import type { Profile, ProfileFields } from '@/api/b';
import { ApiError } from '@/api/http';
import SeniorProfile, { SAVE_FAILED } from '@/app/senior/profile';
import SeniorSignup, { ALREADY, SIGNUP_FAILED } from '@/app/senior/signup';
import { BAD_YEAR, checkProfile, NEED_NAME, NO_REGION } from '@/components/ProfileForm';

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
let mockParams: Record<string, string> = {};
jest.mock('expo-router', () => ({
  useFocusEffect: (run: () => void) => {
    jest.requireActual('react').useEffect(run, []);
  },
  useLocalSearchParams: () => mockParams,
  get router() {
    return mockRouter;
  },
  Stack: { Screen: () => null },
}));
jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockApi = {
  signUpSenior: jest.fn<Promise<Profile>, [ProfileFields]>(),
  fetchProfile: jest.fn<Promise<Profile>, [string]>(),
  saveProfile: jest.fn<Promise<Profile>, [string, ProfileFields]>(),
  searchRegions: jest.fn(),
};
jest.mock('@/api/b', () => ({
  ...jest.requireActual('@/api/b'),
  signUpSenior: (f: ProfileFields) => mockApi.signUpSenior(f),
  fetchProfile: (u: string) => mockApi.fetchProfile(u),
  saveProfile: (u: string, f: ProfileFields) => mockApi.saveProfile(u, f),
  searchRegions: (q: string) => mockApi.searchRegions(q),
}));

const YEOKSAM = { code: '1168064000', name: '서울 강남구 역삼1동' };
const KIM: Profile = {
  userId: 'u_123', name: '김영자', displayName: '김영자 님', birthYear: 1948,
  regionCode: YEOKSAM.code, regionName: YEOKSAM.name,
};

beforeEach(() => {
  mockParams = {};
  Object.values(mockApi).forEach((m) => m.mockReset());
  Object.values(mockRouter).forEach((m) => m.mockReset());
});

test('적은 값 확인: 성함 필수, 호칭은 비우면 성함 + 님, 태어난 해는 네 자리', () => {
  const base = { name: ' 이순자 ', displayName: '', birthYear: '', region: null };
  expect(checkProfile(base)).toEqual({ name: '이순자', displayName: '이순자 님', birthYear: null, regionCode: null });
  expect(checkProfile({ ...base, name: '  ' })).toBe(NEED_NAME);
  for (const y of ['48', '1899', '2027', '19a8']) expect(checkProfile({ ...base, birthYear: y }, 2026)).toBe(BAD_YEAR);
  expect(checkProfile({ ...base, birthYear: '1948', region: YEOKSAM, displayName: '순자 씨' }, 2026)).toEqual(
    { name: '이순자', displayName: '순자 씨', birthYear: 1948, regionCode: YEOKSAM.code });
});

test('가입: 성함과 동네를 적고 가입하면 내 정보로 감', async () => {
  mockApi.searchRegions.mockResolvedValue([YEOKSAM]);
  mockApi.signUpSenior.mockResolvedValue({ ...KIM, userId: 'u_new' });
  await render(<SeniorSignup />);
  await fireEvent.changeText(screen.getByLabelText('성함'), '이순자');
  await fireEvent.changeText(screen.getByLabelText('동네 이름'), '역삼');
  await fireEvent.press(screen.getByRole('button', { name: '동네 찾기' }));
  await fireEvent.press(await screen.findByRole('button', { name: YEOKSAM.name }));
  await fireEvent.press(screen.getByRole('button', { name: '가입하기' }));
  expect(mockApi.searchRegions).toHaveBeenCalledWith('역삼');
  expect(mockApi.signUpSenior).toHaveBeenCalledWith(
    { name: '이순자', displayName: '이순자 님', birthYear: null, regionCode: YEOKSAM.code });
  expect(mockRouter.replace).toHaveBeenCalledWith({ pathname: '/senior/profile', params: { user_id: 'u_new' } });
});

test('가입: 성함이 없으면 보내지 않고, 실패하면 이유를 알려 줌', async () => {
  await render(<SeniorSignup />);
  await fireEvent.press(screen.getByRole('button', { name: '가입하기' }));
  expect(screen.getByText(NEED_NAME)).toBeTruthy();
  expect(mockApi.signUpSenior).not.toHaveBeenCalled();

  await fireEvent.changeText(screen.getByLabelText('성함'), '이순자');
  mockApi.signUpSenior.mockRejectedValueOnce(new ApiError(409, 'ALREADY_SIGNED_UP', 'x'));
  await fireEvent.press(screen.getByRole('button', { name: '가입하기' }));
  expect(await screen.findByText(ALREADY)).toBeTruthy();
  mockApi.signUpSenior.mockRejectedValueOnce(new ApiError(0, 'NETWORK', 'x'));
  await fireEvent.press(screen.getByRole('button', { name: '가입하기' }));
  expect(await screen.findByText(SIGNUP_FAILED)).toBeTruthy();
  expect(mockRouter.replace).not.toHaveBeenCalled();
});

test('동네가 안 나오면 다르게 적어 보라고 함', async () => {
  mockApi.searchRegions.mockResolvedValue([]);
  await render(<SeniorSignup />);
  await fireEvent.changeText(screen.getByLabelText('동네 이름'), '없는동');
  await fireEvent.press(screen.getByRole('button', { name: '동네 찾기' }));
  expect(await screen.findByText(NO_REGION)).toBeTruthy();
});

test('내 정보: 가입 화면이 넘긴 user_id로 보고, 고쳐서 저장', async () => {
  mockParams = { user_id: 'u_new' };
  mockApi.fetchProfile.mockResolvedValue({ ...KIM, displayName: null, birthYear: null });
  mockApi.saveProfile.mockResolvedValue({ ...KIM, displayName: '영자 씨' });
  await render(<SeniorProfile />);
  expect(await screen.findByText('부르는 말: 김영자 님')).toBeTruthy();
  expect(screen.getByText('태어난 해: 안 적음')).toBeTruthy();
  expect(screen.getByText(`사는 동네: ${YEOKSAM.name}`)).toBeTruthy();
  expect(mockApi.fetchProfile).toHaveBeenCalledWith('u_new');

  await fireEvent.press(screen.getByRole('button', { name: '고치기' }));
  expect(screen.getByText(`지금: ${YEOKSAM.name}`)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('어떻게 불러 드릴까요?'), '영자 씨');
  await fireEvent.press(screen.getByRole('button', { name: '저장하기' }));
  expect(mockApi.saveProfile).toHaveBeenCalledWith('u_new',
    { name: '김영자', displayName: '영자 씨', birthYear: null, regionCode: YEOKSAM.code });
  expect(await screen.findByText('부르는 말: 영자 씨')).toBeTruthy();
});

test('내 정보: 동네를 지우고 저장, 실패하면 고치던 칸을 그대로 둠', async () => {
  mockApi.fetchProfile.mockResolvedValue(KIM);
  mockApi.saveProfile.mockRejectedValue(new Error('x'));
  await render(<SeniorProfile />);
  await fireEvent.press(await screen.findByRole('button', { name: '고치기' }));
  await fireEvent.press(screen.getByRole('button', { name: '동네 지우기' }));
  await fireEvent.press(screen.getByRole('button', { name: '저장하기' }));
  expect(mockApi.fetchProfile).toHaveBeenCalledWith('u_123');
  expect(mockApi.saveProfile).toHaveBeenCalledWith('u_123', expect.objectContaining({ regionCode: null }));
  expect(await screen.findByText(SAVE_FAILED)).toBeTruthy();
  expect(screen.getByLabelText('성함')).toBeTruthy();
});

test('API는 B 모양을 앱 값으로 바꿈', async () => {
  const real = jest.requireActual('@/api/b') as typeof import('@/api/b');
  const row = { user_id: 'u_1', name: '이순자', display_name: null, birth_year: 1948, region_code: null, region_name: null };
  const spy = jest.spyOn(globalThis, 'fetch').mockResolvedValue({ ok: true, status: 200, json: async () => row } as Response);
  const fields = { name: '이순자', displayName: null, birthYear: 1948, regionCode: null };
  expect(await real.saveProfile('u_1', fields)).toEqual(
    { userId: 'u_1', name: '이순자', displayName: null, birthYear: 1948, regionCode: null, regionName: null });
  const [url, init] = spy.mock.calls[0];
  expect(String(url)).toMatch(/\/senior\/profile$/);
  expect(init?.method).toBe('PUT');
  expect(JSON.parse(String(init?.body))).toEqual(
    { user_id: 'u_1', name: '이순자', display_name: null, birth_year: 1948, region_code: null });
  await real.signUpSenior(fields);
  expect(String(spy.mock.calls[1][0])).toMatch(/\/senior\/signup$/);
  spy.mockResolvedValue({ ok: true, status: 200, json: async () => ({ regions: [YEOKSAM] }) } as Response);
  expect(await real.searchRegions('역삼')).toEqual([YEOKSAM]);
  expect(String(spy.mock.calls[2][0])).toMatch(/\/regions\?q=%EC%97%AD%EC%82%BC$/);
  spy.mockRestore();
});
