import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { AppState } from 'react-native';

import type { JoinedMeetup, MeetupDetail, MeetupList, Profile, ProfileFields } from '@/api/b';
import type { Meetup } from '@/api/companion';
import { Api } from '@/api/config';
import { ApiError } from '@/api/http';
import MeetupScreen from '@/app/senior/meetups/[id]';
import Meetups from '@/app/senior/meetups/index';
import RegionScreen from '@/app/senior/region';
import * as text from '@/lib/meetups';

const mockPush = jest.fn();
const mockDismissTo = jest.fn();
const mockBack = jest.fn();
// 화면의 useFocusEffect를 모두 다시 돌림 (다른 화면에 갔다가 돌아온 것)
const mockFocus = new Set<() => void>();
const mockRefocus = () => mockFocus.forEach((run) => run());
jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    Stack: { Screen: () => null },
    router: { back: () => mockBack(), push: (...a: unknown[]) => mockPush(...a), dismissTo: (...a: unknown[]) => mockDismissTo(...a) },
    useLocalSearchParams: () => ({ id: 'mt_1' }),
    useFocusEffect: (run: () => void | (() => void)) => {
      const [n, setN] = React.useState(0);
      React.useEffect(() => {
        const again = () => setN((x: number) => x + 1);
        mockFocus.add(again);
        return () => {
          mockFocus.delete(again);
        };
      }, []);
      React.useEffect(run, [run, n]);
    },
  };
});
jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});
const mockSpeak = jest.fn((_text: string) => new Promise<void>(() => {}));
jest.mock('@/voice/speaker', () => ({ speak: (t: string) => mockSpeak(t), stopSpeaking: jest.fn() }));

const mockList = jest.fn<Promise<MeetupList>, []>();
const mockJoined = jest.fn<Promise<JoinedMeetup[]>, []>();
const mockDetail = jest.fn<Promise<MeetupDetail | null>, []>();
const mockJoin = jest.fn<Promise<number>, [string, string]>();
const mockLeave = jest.fn<Promise<number>, [string, string]>();
const mockSave = jest.fn<Promise<Profile>, [string, ProfileFields]>();
jest.mock('@/api/b', () => ({
  ...jest.requireActual('@/api/b'),
  fetchMeetups: () => mockList(),
  fetchJoinedMeetups: () => mockJoined(),
  fetchMeetup: () => mockDetail(),
  fetchProfile: async () => mockProfile,
  saveProfile: (u: string, f: ProfileFields) => mockSave(u, f),
  joinMeetup: (u: string, m: string) => mockJoin(u, m),
  leaveMeetup: (u: string, m: string) => mockLeave(u, m),
}));

const choir: Meetup = {
  meetupId: 'mt_1', title: '토요 노래 교실', hobby: '노래', placeName: '역삼문화센터', regionName: '서울 강남구 역삼1동',
  startsAt: '2030-12-14T10:30:00+09:00', capacity: 10, joinedCount: 6,
};
const mockProfile: Profile = {
  userId: 'u_123', name: '김영자', displayName: '김영자 님', birthYear: 1948, regionCode: '1168064000', regionName: '역삼1동',
};
const brush: JoinedMeetup = { ...choir, meetupId: 'mt_2', title: '붓글씨', hostActive: true };
const open: MeetupDetail = { ...choir, hostActive: true, isMember: false, isHost: false, isOpen: true };

beforeEach(() => {
  jest.clearAllMocks();
  mockList.mockReset().mockResolvedValue({ meetups: [choir], emptyReason: null });
  mockJoined.mockReset().mockResolvedValue([]);
  mockDetail.mockReset().mockResolvedValue(open);
  mockJoin.mockReset().mockResolvedValue(7);
  mockLeave.mockReset().mockResolvedValue(6);
});

describe('문구', () => {
  it('날짜·시각·자리', () => {
    expect(text.meetupWhen(choir, '2030-12-13')).toBe('12월 14일 토요일 (내일) 오전 10시 반');
    expect(text.seatsText(choir)).toBe('6명 참여 · 자리 4개 남음');
    expect(text.seatsText({ capacity: 6, joinedCount: 6 })).toBe('6명 참여 · 자리 없음');
  });
  it('참여할 수 없는 까닭', () => {
    expect(text.cannotJoin(open)).toBeNull();
    expect(text.cannotJoin({ ...open, joinedCount: 10 })).toBe(text.FULL);
    expect(text.cannotJoin({ ...open, isOpen: false })).toBe(text.CLOSED);
  });
});

describe('B 호출', () => {
  const realFetch = globalThis.fetch;
  afterEach(() => {
    globalThis.fetch = realFetch;
  });
  const api = jest.requireActual<typeof import('@/api/b')>('@/api/b');
  const row = {
    meetup_id: 'mt_1', title: choir.title, hobby: '노래', place_name: choir.placeName, region_name: choir.regionName,
    starts_at: choir.startsAt, capacity: 10, joined_count: 6, host_active: true,
  };
  const respond = (status: number, body: unknown) => {
    const f = jest.fn().mockResolvedValue({ ok: status < 400, status, json: async () => body });
    globalThis.fetch = f;
    return f;
  };

  it('목록과 상세를 앱 모양으로', async () => {
    const f = respond(200, { meetups: [row], empty_reason: null });
    expect(await api.fetchMeetups('u_123')).toEqual({ meetups: [choir], emptyReason: null });
    expect(f.mock.calls[0][0]).toBe(`${Api.meetup}/senior/meetups?user_id=u_123&limit=10`);
    expect(await api.fetchJoinedMeetups('u_123')).toEqual([{ ...choir, hostActive: true }]);
    respond(200, { ...row, is_member: false, is_host: false, is_open: true });
    expect(await api.fetchMeetup('u_123', 'mt_1')).toEqual(open);
  });
  it('없는 모임만 null, 경로가 없는 404는 오류', async () => {
    respond(404, { error: { code: 'MEETUP_NOT_FOUND', message: '' } });
    expect(await api.fetchMeetup('u_123', 'mt_1')).toBeNull();
    respond(404, { error: { code: 'ROUTE_NOT_FOUND', message: '' } });
    await expect(api.fetchMeetup('u_123', 'mt_1')).rejects.toThrow();
  });
  it('참여·취소 요청', async () => {
    const f = respond(200, { meetup_id: 'mt_1', joined_count: 7 });
    expect(await api.joinMeetup('u_123', 'mt_1')).toBe(7);
    await api.leaveMeetup('u_123', 'mt_1');
    expect(f.mock.calls.map((c) => c[0])).toEqual(['join', 'leave'].map((a) => `${Api.meetup}/senior/meetups/mt_1/${a}`));
    expect(JSON.parse(f.mock.calls[0][1].body)).toEqual({ user_id: 'u_123' });
  });
});

describe('M1 목록', () => {
  it('참여한 모임과 추천, 누르면 상세로', async () => {
    mockJoined.mockResolvedValue([brush]);
    await render(<Meetups />);
    expect(await screen.findByText('참여하기로 한 모임')).toBeTruthy();
    expect(screen.getByText('붓글씨')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText(/^토요 노래 교실\./));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/senior/meetups/[id]', params: { id: 'mt_1' } });
    await fireEvent.press(screen.getByLabelText('🔊 읽어 주기'));
    expect(mockSpeak.mock.calls[0][0]).toContain('참여하기로 한 모임이에요. 붓글씨.');
  });
  it('참여한 모임만 못 받으면 알리고 추천은 보여 줌', async () => {
    mockJoined.mockRejectedValue(new Error('x'));
    await render(<Meetups />);
    expect(await screen.findByText(text.JOINED_LOAD_FAILED)).toBeTruthy();
    expect(screen.getByText('토요 노래 교실')).toBeTruthy();
  });
  it('동네가 없으면 내 정보로', async () => {
    mockList.mockResolvedValue({ meetups: [], emptyReason: 'no_region' });
    await render(<Meetups />);
    expect(await screen.findByText(text.EMPTY.no_region)).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('내 동네 정하기'));
    expect(mockPush).toHaveBeenCalledWith('/senior/region');
  });
  it('동네를 저장하면 모임으로 돌아옴', async () => {
    mockSave.mockResolvedValue(mockProfile);
    await render(<RegionScreen />);
    await fireEvent.press(await screen.findByLabelText('저장하기'));
    await waitFor(() => expect(mockBack).toHaveBeenCalled());
    expect(mockSave.mock.calls[0][1].regionCode).toBe('1168064000');
  });
  it('추천만 못 받아도 참여한 모임은 보임', async () => {
    mockList.mockRejectedValue(new Error('x'));
    mockJoined.mockResolvedValue([brush]);
    await render(<Meetups />);
    expect(await screen.findByText('붓글씨')).toBeTruthy();
    expect(screen.getByText(text.LIST_LOAD_FAILED)).toBeTruthy();
  });
  it('둘 다 못 받으면 오류 화면', async () => {
    mockList.mockRejectedValue(new Error('x'));
    mockJoined.mockRejectedValue(new Error('x'));
    await render(<Meetups />);
    expect(await screen.findByText('다시 불러오기')).toBeTruthy();
    expect(screen.queryByText('이런 모임은 어떠세요?')).toBeNull();
  });
  it('돌아왔을 때 참여한 모임을 못 받아도 보이던 것을 둠', async () => {
    mockJoined.mockResolvedValueOnce([brush]).mockRejectedValue(new Error('x'));
    await render(<Meetups />);
    await screen.findByText('붓글씨');
    await act(async () => mockRefocus());
    expect(await screen.findByText(text.JOINED_STALE)).toBeTruthy();
    expect(screen.getByText('붓글씨')).toBeTruthy();
  });
  it('참여한 모임이 없다가 새로 못 받으면 알림', async () => {
    mockJoined.mockResolvedValueOnce([]).mockRejectedValue(new Error('x'));
    await render(<Meetups />);
    await screen.findByText('토요 노래 교실');
    expect(screen.queryByText(text.JOINED_LOAD_FAILED)).toBeNull();
    await act(async () => mockRefocus());
    expect(await screen.findByText(text.JOINED_LOAD_FAILED)).toBeTruthy();
  });
  it('주최자가 이용을 멈춘 모임을 알림', async () => {
    mockJoined.mockResolvedValue([{ ...brush, hostActive: false }]);
    await render(<Meetups />);
    expect(await screen.findByText(text.HOST_GONE)).toBeTruthy();
  });
});

describe('M2 상세', () => {
  it('안내를 보고 버튼 하나로 참여. 다시 받기가 실패해도 결과가 보임', async () => {
    mockDetail.mockResolvedValueOnce(open).mockRejectedValue(new Error('x'));
    await render(<MeetupScreen />);
    expect(await screen.findByText(text.SAFETY_NOTICE)).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('참여할게요'));
    expect(await screen.findByText(text.JOINED)).toBeTruthy();
    expect(mockJoin).toHaveBeenCalledWith('u_123', 'mt_1');
    expect(screen.getByText('7명 참여 · 자리 3개 남음')).toBeTruthy();
    expect(screen.getByLabelText('참여 취소하기')).toBeTruthy();
  });
  it('취소는 한 번 더 묻고', async () => {
    mockDetail.mockResolvedValueOnce({ ...open, isMember: true, joinedCount: 7 });
    await render(<MeetupScreen />);
    await fireEvent.press(await screen.findByLabelText('참여 취소하기'));
    expect(mockLeave).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByLabelText('네, 취소할게요'));
    expect(await screen.findByText(text.LEFT)).toBeTruthy();
    expect(screen.getByLabelText('참여할게요')).toBeTruthy();
  });
  it('그 사이 자리가 차면 알리고 다시 받음', async () => {
    mockJoin.mockRejectedValue(new ApiError(409, 'MEETUP_FULL', ''));
    mockDetail.mockResolvedValueOnce(open).mockResolvedValue({ ...open, joinedCount: 10 });
    await render(<MeetupScreen />);
    await fireEvent.press(await screen.findByLabelText('참여할게요'));
    await waitFor(() => expect(screen.queryByLabelText('참여할게요')).toBeNull());
    expect(screen.getAllByText(text.FULL)).toHaveLength(1);
  });
  it('연결 실패면 버튼을 그대로 두고 안내', async () => {
    mockJoin.mockRejectedValue(new ApiError(0, 'NETWORK', ''));
    await render(<MeetupScreen />);
    await fireEvent.press(await screen.findByLabelText('참여할게요'));
    expect(await screen.findByText(text.JOIN_FAILED)).toBeTruthy();
    expect(screen.getByLabelText('참여할게요')).toBeTruthy();
  });
  it('응답을 못 받았지만 참여됐으면 참여했다고', async () => {
    mockJoin.mockRejectedValue(new ApiError(0, 'NETWORK', ''));
    mockDetail.mockResolvedValueOnce(open).mockResolvedValue({ ...open, isMember: true, joinedCount: 7 });
    await render(<MeetupScreen />);
    await fireEvent.press(await screen.findByLabelText('참여할게요'));
    expect(await screen.findByText(text.JOINED)).toBeTruthy();
    expect(screen.getByLabelText('참여 취소하기')).toBeTruthy();
  });
  it('다시 받기도 실패하면 확인하지 못했다고', async () => {
    mockJoin.mockRejectedValue(new ApiError(0, 'NETWORK', ''));
    mockDetail.mockResolvedValueOnce(open).mockRejectedValue(new Error('x'));
    await render(<MeetupScreen />);
    await fireEvent.press(await screen.findByLabelText('참여할게요'));
    expect(await screen.findByText(text.UNSURE)).toBeTruthy();
  });
  it('이미 취소된 것을 다시 취소하면 취소했다고', async () => {
    mockLeave.mockRejectedValue(new ApiError(404, 'MEETUP_NOT_FOUND', ''));
    mockDetail.mockResolvedValueOnce({ ...open, isMember: true }).mockResolvedValue(null);
    await render(<MeetupScreen />);
    await fireEvent.press(await screen.findByLabelText('참여 취소하기'));
    await fireEvent.press(screen.getByLabelText('네, 취소할게요'));
    expect(await screen.findByText(text.MEETUP_GONE)).toBeTruthy();
    expect(screen.getByText(text.LEFT)).toBeTruthy();
  });
  it('다시 열었을 때 옛 결과 말은 지움', async () => {
    await render(<MeetupScreen />);
    mockDetail.mockResolvedValueOnce({ ...open, isMember: true }).mockResolvedValue(open);
    await fireEvent.press(await screen.findByLabelText('참여할게요'));
    expect(await screen.findByText(text.JOINED)).toBeTruthy();
    await act(async () => mockRefocus());
    await waitFor(() => expect(screen.queryByText(text.JOINED)).toBeNull());
    expect(screen.getByLabelText('참여할게요')).toBeTruthy();
  });
  it('앱으로 돌아오면 다시 받음', async () => {
    const add = jest.spyOn(AppState, 'addEventListener');
    await render(<MeetupScreen />);
    await screen.findByLabelText('참여할게요');
    const before = mockDetail.mock.calls.length;
    const onChange = add.mock.calls.filter((c) => c[0] === 'change').at(-1)![1];
    await act(async () => onChange('active'));
    expect(mockDetail.mock.calls.length).toBe(before + 1);
    add.mockRestore();
  });
  it('자정이 지나면 다시 받음', async () => {
    jest.useFakeTimers();
    try {
      await render(<MeetupScreen />);
      await act(async () => {});
      const before = mockDetail.mock.calls.length;
      await act(async () => jest.advanceTimersByTime(24 * 60 * 60 * 1000 + 2000));
      expect(mockDetail.mock.calls.length).toBeGreaterThan(before);
    } finally {
      jest.useRealTimers();
    }
  });
  it('주최자가 이용을 멈췄으면 알리고 취소는 됨', async () => {
    mockDetail.mockResolvedValue({ ...open, isMember: true, hostActive: false, isOpen: false });
    await render(<MeetupScreen />);
    expect(await screen.findByText(text.HOST_GONE)).toBeTruthy();
    expect(screen.getByLabelText('참여 취소하기')).toBeTruthy();
  });
  it('내가 연 모임은 취소 버튼이 없음', async () => {
    mockDetail.mockResolvedValue({ ...open, isMember: true, isHost: true });
    await render(<MeetupScreen />);
    expect(await screen.findByText('내가 연 모임이에요.')).toBeTruthy();
    expect(screen.queryByLabelText('참여 취소하기')).toBeNull();
  });
  it('볼 수 없는 모임', async () => {
    mockDetail.mockResolvedValue(null);
    await render(<MeetupScreen />);
    expect(await screen.findByText(text.MEETUP_GONE)).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('동네 모임으로'));
    expect(mockDismissTo).toHaveBeenCalledWith('/senior/meetups');
  });
});
