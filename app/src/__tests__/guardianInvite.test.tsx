import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Share } from 'react-native';

import type { AcceptedInvite, GuardianInvite, GuardianSignup, SeniorGuardian } from '@/api/b';
import { ApiError } from '@/api/http';
import GuardianAccept, { ACCEPT_ERRORS, ACCEPT_FAILED, NEED_NAME } from '@/app/guardian/accept';
import SeniorGuardians, { DISCONNECT_FAILED, inviteMessage, NO_GUARDIANS, untilLabel } from '@/app/senior/guardians';

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
let mockParams: Record<string, string> = {};
let mockFocused = true;
jest.mock('expo-router', () => ({
  useFocusEffect: (run: () => () => void) => {
    jest.requireActual('react').useEffect(() => (mockFocused ? run() : undefined), [run, mockFocused]);
  },
  useLocalSearchParams: () => mockParams,
  get router() {
    return mockRouter;
  },
  Stack: { Screen: () => null },
}));
jest.mock('expo-linking', () => ({
  createURL: (path: string, o: { queryParams: { code: string } }) => `senioraicompanion://${path.slice(1)}?code=${o.queryParams.code}`,
}));
jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockApi = {
  fetchSeniorGuardians: jest.fn<Promise<SeniorGuardian[]>, [string]>(),
  disconnectGuardian: jest.fn<Promise<SeniorGuardian[]>, [string, string]>(),
  createGuardianInvite: jest.fn<Promise<GuardianInvite>, [string, string | null]>(),
  acceptGuardianInvite: jest.fn<Promise<AcceptedInvite>, [string, GuardianSignup]>(),
};
jest.mock('@/api/b', () => ({
  ...jest.requireActual('@/api/b'),
  fetchSeniorGuardians: (u: string) => mockApi.fetchSeniorGuardians(u),
  disconnectGuardian: (u: string, g: string) => mockApi.disconnectGuardian(u, g),
  createGuardianInvite: (u: string, r: string | null) => mockApi.createGuardianInvite(u, r),
  acceptGuardianInvite: (c: string, s: GuardianSignup) => mockApi.acceptGuardianInvite(c, s),
}));

const DAUGHTER: SeniorGuardian = { guardianId: 'u_789', relation: '딸', displayName: '지은 님', phone: null };
const INVITE: GuardianInvite = { code: 'ABCD2345', relation: '아들', expiresAt: '2026-12-06T10:00:00+09:00' };

beforeEach(() => {
  mockParams = {};
  mockFocused = true;
  Object.values(mockApi).forEach((m) => m.mockReset());
  Object.values(mockRouter).forEach((m) => m.mockReset());
});

test('초대 글: 코드, 수락 화면 링크, 기한', () => {
  expect(untilLabel(INVITE.expiresAt)).toBe('12월 6일 오전 10시까지');
  const text = inviteMessage(INVITE);
  expect(text).toContain('ABCD2345');
  expect(text).toContain('senioraicompanion://guardian/accept?code=ABCD2345');
  expect(text).toContain('12월 6일 오전 10시까지 한 번만');
});

test('내 보호자: 초대 코드를 만들어 공유 창으로 보냄', async () => {
  mockApi.fetchSeniorGuardians.mockResolvedValue([]);
  mockApi.createGuardianInvite.mockResolvedValue(INVITE);
  const share = jest.spyOn(Share, 'share').mockResolvedValue({ action: 'sharedAction', activityType: undefined });
  await render(<SeniorGuardians />);
  expect(await screen.findByText(NO_GUARDIANS)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('초대할 분과의 관계'), ' 아들 ');
  await fireEvent.press(screen.getByRole('button', { name: '초대 코드 만들기' }));
  expect(mockApi.createGuardianInvite).toHaveBeenCalledWith('u_123', '아들');
  expect(await screen.findByText('ABCD2345')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: '카카오톡 등으로 보내기' }));
  expect(share).toHaveBeenCalledWith({ message: inviteMessage(INVITE) });
});

test('내 보호자: 한 번 더 묻고 연결을 끊음, 실패하면 그대로', async () => {
  mockParams = { user_id: 'u_new' };
  mockApi.fetchSeniorGuardians.mockResolvedValueOnce([DAUGHTER]).mockResolvedValue([]);
  mockApi.disconnectGuardian.mockRejectedValueOnce(new ApiError(0, 'NETWORK', 'x')).mockResolvedValueOnce([]);
  await render(<SeniorGuardians />);
  await fireEvent.press(await screen.findByRole('button', { name: '연결 끊기' }));
  await fireEvent.press(screen.getByRole('button', { name: '네, 끊을게요' }));
  expect(await screen.findByText(DISCONNECT_FAILED)).toBeTruthy();
  expect(screen.getByText('지은 님')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: '네, 끊을게요' }));
  expect(mockApi.disconnectGuardian).toHaveBeenLastCalledWith('u_new', 'u_789');
  await waitFor(() => expect(screen.queryByText('지은 님')).toBeNull());
  expect(screen.getByText(NO_GUARDIANS)).toBeTruthy();
});

test('내 보호자: 연결을 끊기 전에 시작한 조회가 늦게 와도 끊은 보호자가 다시 보이지 않음', async () => {
  let resolveOld!: (guardians: SeniorGuardian[]) => void;
  let resolveNew!: (guardians: SeniorGuardian[]) => void;
  const oldList = new Promise<SeniorGuardian[]>((resolve) => { resolveOld = resolve; });
  const newList = new Promise<SeniorGuardian[]>((resolve) => { resolveNew = resolve; });
  mockApi.fetchSeniorGuardians.mockResolvedValueOnce([DAUGHTER])
    .mockReturnValueOnce(oldList).mockReturnValueOnce(newList);
  mockApi.disconnectGuardian.mockResolvedValueOnce([]);
  const { rerender } = await render(<SeniorGuardians />);
  expect(await screen.findByText('지은 님')).toBeTruthy();
  mockFocused = false;
  await rerender(<SeniorGuardians />);
  mockFocused = true;
  await rerender(<SeniorGuardians />);
  expect(mockApi.fetchSeniorGuardians).toHaveBeenCalledTimes(2);

  await fireEvent.press(screen.getByRole('button', { name: '연결 끊기' }));
  await fireEvent.press(screen.getByRole('button', { name: '네, 끊을게요' }));
  expect(await screen.findByText(NO_GUARDIANS)).toBeTruthy();
  await act(async () => resolveOld([DAUGHTER]));
  expect(screen.queryByText('지은 님')).toBeNull();

  await act(async () => resolveNew([{ ...DAUGHTER, guardianId: 'u_790', displayName: '민수 님' }]));
  expect(screen.getByText('민수 님')).toBeTruthy();
});

test('수락: 링크의 코드가 채워져 있고 이름을 적으면 연결', async () => {
  mockParams = { code: 'ABCD2345' };
  mockApi.acceptGuardianInvite.mockResolvedValue({ guardianId: 'u_9', seniorId: 'u_123', seniorName: '김영자 님', relation: '딸' });
  await render(<GuardianAccept />);
  await fireEvent.press(screen.getByRole('button', { name: '연결하기' }));
  expect(screen.getByText(NEED_NAME)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('내 이름'), ' 김민수 ');
  await fireEvent.changeText(screen.getByLabelText('휴대폰 번호 (적지 않아도 돼요)'), '010-1111-2222');
  await fireEvent.press(screen.getByRole('button', { name: '연결하기' }));
  expect(mockApi.acceptGuardianInvite).toHaveBeenCalledWith('ABCD2345', { name: '김민수', displayName: null, phone: '010-1111-2222' });
  expect(await screen.findByText('김영자 님')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: '보호자 홈으로' }));
  expect(mockRouter.replace).toHaveBeenCalledWith('/guardian');
});

test('수락: 쓰였거나 지난 코드는 새 코드를 받으라고 안내', async () => {
  await render(<GuardianAccept />);
  await fireEvent.changeText(screen.getByLabelText('초대 코드'), 'abcd2345');
  await fireEvent.changeText(screen.getByLabelText('내 이름'), '김민수');
  for (const code of ['INVITE_USED', 'INVITE_EXPIRED', 'INVITE_NOT_FOUND']) {
    mockApi.acceptGuardianInvite.mockRejectedValueOnce(new ApiError(409, code, 'x'));
    await fireEvent.press(screen.getByRole('button', { name: '연결하기' }));
    expect(await screen.findByText(ACCEPT_ERRORS[code])).toBeTruthy();
  }
  mockApi.acceptGuardianInvite.mockRejectedValueOnce(new ApiError(0, 'NETWORK', 'x'));
  await fireEvent.press(screen.getByRole('button', { name: '연결하기' }));
  expect(await screen.findByText(ACCEPT_FAILED)).toBeTruthy();
});
