import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';

import type { Interest, Profile, ProfileFields } from '@/api/b';
import { ApiError } from '@/api/http';
import SeniorProfile, { INTERESTS_FAILED, NO_INTERESTS, REMOVE_FAILED, SAVE_FAILED } from '@/app/senior/(tabs)/profile';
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
  fetchInterests: jest.fn<Promise<Interest[]>, [string]>(),
  removeInterest: jest.fn<Promise<Interest[]>, [string, string]>(),
};
jest.mock('@/api/b', () => ({
  ...jest.requireActual('@/api/b'),
  signUpSenior: (f: ProfileFields) => mockApi.signUpSenior(f),
  fetchProfile: (u: string) => mockApi.fetchProfile(u),
  saveProfile: (u: string, f: ProfileFields) => mockApi.saveProfile(u, f),
  searchRegions: (q: string) => mockApi.searchRegions(q),
  fetchInterests: (u: string) => mockApi.fetchInterests(u),
  removeInterest: (u: string, n: string) => mockApi.removeInterest(u, n),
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
  mockApi.fetchInterests.mockResolvedValue([]);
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

test('내 정보 탭에서 보호자 관리·보여 줄 것 설정으로 감', async () => {
  mockApi.fetchProfile.mockResolvedValue(KIM);
  await render(<SeniorProfile />);
  await fireEvent.press(await screen.findByRole('button', { name: '내 보호자' }));
  expect(mockRouter.push).toHaveBeenCalledWith('/senior/guardians');
  await fireEvent.press(screen.getByRole('button', { name: '보호자에게 보여 줄 것' }));
  expect(mockRouter.push).toHaveBeenCalledWith('/senior/sharing');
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

test.each([
  ['김영자 님', '', '김영순 님'],
  ['영자 씨', '영자 씨', '영자 씨'],
])('내 정보: 이름을 바꿀 때 기존 호칭이 %s인 경우', async (displayName, initialValue, savedDisplayName) => {
  mockApi.fetchProfile.mockResolvedValue({ ...KIM, displayName });
  mockApi.saveProfile.mockResolvedValue({ ...KIM, name: '김영순', displayName: savedDisplayName });
  await render(<SeniorProfile />);
  await fireEvent.press(await screen.findByRole('button', { name: '고치기' }));
  expect(screen.getByLabelText('어떻게 불러 드릴까요?')).toHaveProp('value', initialValue);
  await fireEvent.changeText(screen.getByLabelText('성함'), '김영순');
  await fireEvent.press(screen.getByRole('button', { name: '저장하기' }));
  expect(mockApi.saveProfile).toHaveBeenCalledWith('u_123',
    expect.objectContaining({ name: '김영순', displayName: savedDisplayName }));
  expect(await screen.findByText(`부르는 말: ${savedDisplayName}`)).toBeTruthy();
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

test('홈 호칭은 앱 토큰 경로 GET /senior/profile에서 (서버 키가 필요한 /users/{id} 아님)', async () => {
  const real = jest.requireActual('@/api/b') as typeof import('@/api/b');
  const row = { user_id: 'u_1', name: '이순자', display_name: '순자 씨', birth_year: null, region_code: null, region_name: null };
  const spy = jest.spyOn(globalThis, 'fetch').mockResolvedValue({ ok: true, status: 200, json: async () => row } as Response);
  expect(await real.fetchMyName('u_1')).toBe('순자 씨');
  expect(String(spy.mock.calls[0][0])).toMatch(/\/senior\/profile\?user_id=u_1$/);
  spy.mockResolvedValue({ ok: true, status: 200, json: async () => ({ ...row, display_name: null }) } as Response);
  expect(await real.fetchMyName('u_1')).toBe('이순자 님');
  spy.mockRestore();
});

describe('좋아하시는 것 (#53)', () => {
  const SEOYE: Interest = { name: '서예', source: 'manual', addedAt: '2026-11-20T19:10:00+09:00', originalText: null };
  const HIKE: Interest = { name: '등산', source: 'voice', addedAt: '2026-11-21T10:00:00+09:00', originalText: '주말마다 산에 가요' };

  beforeEach(() => mockApi.fetchProfile.mockResolvedValue(KIM));

  test('보여 주고, 한 번 더 물은 뒤 지움', async () => {
    mockApi.fetchInterests.mockResolvedValue([SEOYE, HIKE]);
    mockApi.removeInterest.mockResolvedValue([SEOYE]);
    await render(<SeniorProfile />);
    expect(await screen.findByText('등산')).toBeTruthy();
    expect(screen.getByText('이렇게 말씀하셔서 넣었어요: "주말마다 산에 가요"')).toBeTruthy();
    expect(mockApi.fetchInterests).toHaveBeenCalledWith('u_123');

    await fireEvent.press(screen.getAllByRole('button', { name: '지우기' })[1]);
    expect(mockApi.removeInterest).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByRole('button', { name: '네, 지울게요' }));
    expect(mockApi.removeInterest).toHaveBeenCalledWith('u_123', '등산');
    await waitFor(() => expect(screen.queryByText('등산')).toBeNull());
    expect(screen.getByText('서예')).toBeTruthy();
  });

  test('그만두면 지우지 않음, 실패하면 남겨 두고 알림', async () => {
    mockApi.fetchInterests.mockResolvedValue([SEOYE]);
    mockApi.removeInterest.mockRejectedValue(new Error('x'));
    await render(<SeniorProfile />);
    await fireEvent.press(await screen.findByRole('button', { name: '지우기' }));
    await fireEvent.press(screen.getByRole('button', { name: '그만두기' }));
    expect(screen.queryByRole('button', { name: '네, 지울게요' })).toBeNull();
    await fireEvent.press(screen.getByRole('button', { name: '지우기' }));
    await fireEvent.press(screen.getByRole('button', { name: '네, 지울게요' }));
    expect(await screen.findByText(REMOVE_FAILED)).toBeTruthy();
    expect(screen.getByText('서예')).toBeTruthy();
  });

  test('이미 삭제된 관심사는 목록과 확인창에서 사라짐', async () => {
    mockApi.fetchInterests.mockResolvedValue([SEOYE, HIKE]);
    mockApi.removeInterest.mockRejectedValue(new ApiError(404, 'NOT_FOUND', '지금 관심사에 없는 이름입니다'));
    await render(<SeniorProfile />);
    await screen.findByText('등산');
    await fireEvent.press(screen.getAllByRole('button', { name: '지우기' })[1]);
    await fireEvent.press(screen.getByRole('button', { name: '네, 지울게요' }));
    await waitFor(() => expect(screen.queryByText('등산')).toBeNull());
    expect(screen.queryByText(REMOVE_FAILED)).toBeNull();
    expect(screen.queryByRole('button', { name: '네, 지울게요' })).toBeNull();
    expect(screen.getByText('서예')).toBeTruthy();
  });

  test('없으면 안내', async () => {
    await render(<SeniorProfile />);
    expect(await screen.findByText(NO_INTERESTS)).toBeTruthy();
  });

  test('못 불러와도 프로필은 보이고, 다시 불러옴', async () => {
    mockApi.fetchInterests.mockRejectedValueOnce(new Error('x')).mockResolvedValueOnce([SEOYE]);
    await render(<SeniorProfile />);
    expect(await screen.findByText(INTERESTS_FAILED)).toBeTruthy();
    expect(screen.getByText('성함: 김영자')).toBeTruthy();
    await fireEvent.press(screen.getByRole('button', { name: '좋아하시는 것 다시 불러오기' }));
    expect(await screen.findByText('서예')).toBeTruthy();
  });

  test('API: 원문이 없으면 null, 지우기는 이름을 쿼리로', async () => {
    const real = jest.requireActual('@/api/b') as typeof import('@/api/b');
    const body = { user_id: 'u_123', interests: [{ name: '서예', source: 'manual', added_at: SEOYE.addedAt }] };
    const spy = jest.spyOn(globalThis, 'fetch').mockResolvedValue({ ok: true, status: 200, json: async () => body } as Response);
    expect(await real.fetchInterests('u_123')).toEqual([SEOYE]);
    await real.removeInterest('u_123', '서예');
    const [url, init] = spy.mock.calls[1];
    expect(init?.method).toBe('DELETE');
    expect(String(url)).toMatch(/\/senior\/interests\?user_id=u_123&name=%EC%84%9C%EC%98%88$/);
    spy.mockRestore();
  });
});
