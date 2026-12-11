import { fireEvent, render, screen } from '@testing-library/react-native';

import { fetchRecommendations, type Recommendation } from '@/api/companion';
import { Api } from '@/api/config';
import RecommendationDetail from '@/app/senior/recommendations/[index]';
import Recommendations from '@/app/senior/recommendations/index';
import {
  listSpeech,
  NO_RECOMMENDATIONS,
  RECOMMENDATION_GONE,
  recommendationAt,
  rememberRecommendations,
  seatsLeft,
  todoDraft,
  WEATHER_CREDIT,
} from '@/lib/recommend';
import { SPEECH_RATE } from '@/lib/talk';

const mockPush = jest.fn();
const mockReplace = jest.fn();
let mockParams: Record<string, string> = {};
jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    Stack: { Screen: () => null },
    router: { push: (...a: unknown[]) => mockPush(...a), replace: (...a: unknown[]) => mockReplace(...a) },
    useLocalSearchParams: () => mockParams,
    useFocusEffect: (run: () => void | (() => void)) => React.useEffect(run, [run]),
  };
});

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

const mockSpeak = jest.fn((_text: string, _rate: number) => new Promise<void>(() => {}));  // 읽는 중으로 둠
const mockStop = jest.fn();
jest.mock('@/voice/speaker', () => ({
  speak: (text: string, rate: number) => mockSpeak(text, rate),
  stopSpeaking: () => mockStop(),
}));

const mockFetch = jest.fn<Promise<Recommendation[]>, [string]>();
jest.mock('@/api/companion', () => ({
  ...jest.requireActual('@/api/companion'),
  fetchRecommendations: (u: string) => mockFetch(u),
}));

const walk: Recommendation = {
  activity: '동네 산책',
  kind: 'weather',
  say: '오늘은 맑아서 동네를 천천히 걸어 보시면 어떨까요?',
  meetup: null,
  meetupSay: null,
  notice: null,
  speech: '오늘은 맑아서 동네를 천천히 걸어 보시면 어떨까요?',
};
const choir: Recommendation = {
  activity: '노래 교실',
  kind: 'hobby',
  say: '노래를 좋아하신다고 하셨지요. 함께 불러 보시면 즐거우실 거예요.',
  meetup: {
    meetupId: 'mt_1',
    title: '토요 노래 교실',
    hobby: '노래',
    placeName: '역삼문화센터',
    regionName: '서울 강남구 역삼1동',
    startsAt: '2026-12-12T10:00:00+09:00',
    capacity: 10,
    joinedCount: 6,
  },
  meetupSay: "12월 12일 토요일 오전 10시에 역삼문화센터에서 '토요 노래 교실' 모임이 있대요. 자리가 4개 남았어요.",
  notice: '모임에서 돈을 빌려 달라거나 투자하라는 사람이 있으면 바로 알려 주세요.',
  speech: '노래를 좋아하신다고 … (전체)',
};

beforeEach(() => {
  mockFetch.mockReset().mockResolvedValue([walk, choir]);
  mockPush.mockReset();
  mockReplace.mockReset();
  mockSpeak.mockClear();
  mockStop.mockClear();
  mockParams = {};
  rememberRecommendations([]);
});

describe('A GET /recommendations', () => {
  const realFetch = globalThis.fetch;
  afterEach(() => {
    globalThis.fetch = realFetch;
  });

  it('앱 모양으로 바꿈', async () => {
    const fetch = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        recommendations: [
          {
            activity: '노래 교실', kind: 'hobby', say: 's', speech: 'all', meetup_say: 'm', notice: null,
            meetup: {
              meetup_id: 'mt_1', title: 't', hobby: '노래', place_name: 'p', region_name: 'r',
              starts_at: '2026-12-12T10:00:00+09:00', capacity: 10, joined_count: 6,
            },
          },
          { activity: '산책', kind: 'daily', say: 's2', speech: 's2', meetup: null, meetup_say: null, notice: null },
        ],
      }),
    });
    globalThis.fetch = fetch;
    const recs = await jest.requireActual<typeof import('@/api/companion')>('@/api/companion').fetchRecommendations('u_123');
    expect(fetch.mock.calls[0][0]).toBe(`${Api.companion}/recommendations?user_id=u_123`);
    expect(recs[0].meetup).toEqual({
      meetupId: 'mt_1', title: 't', hobby: '노래', placeName: 'p', regionName: 'r',
      startsAt: '2026-12-12T10:00:00+09:00', capacity: 10, joinedCount: 6,
    });
    expect(recs[0]).toMatchObject({ meetupSay: 'm', notice: null, speech: 'all' });
    expect(recs[1].meetup).toBeNull();
    expect(fetchRecommendations).toBeDefined();
  });
});

describe('규칙', () => {
  it('목록 읽어 주기는 활동과 권하는 말만', () => {
    expect(listSpeech([walk, choir])).toBe(
      `오늘의 추천은 두 가지예요. 동네 산책. ${walk.say} 노래 교실. ${choir.say}`,
    );
    expect(listSpeech([])).toBe(NO_RECOMMENDATIONS);
  });

  it('할 일로 적을 때 모임은 일정(모임 이름), 그 밖은 할 일(활동 이름)', () => {
    expect(todoDraft(choir)).toEqual({ title: '토요 노래 교실', kind: 'appointment' });
    expect(todoDraft(walk)).toEqual({ title: '동네 산책', kind: 'task' });
  });

  it('남은 자리, 다 찼으면 null', () => {
    expect(seatsLeft(choir)).toBe(4);
    expect(seatsLeft({ ...choir, meetup: { ...choir.meetup!, joinedCount: 10 } })).toBeNull();
    expect(seatsLeft(walk)).toBeNull();
  });

  it('상세는 목록이 받은 추천을 번호로', () => {
    rememberRecommendations([walk, choir]);
    expect(recommendationAt(1)).toBe(choir);
    for (const bad of [2, -1, 0.5, NaN]) expect(recommendationAt(bad)).toBeNull();
  });
});

describe('오늘의 추천 화면', () => {
  it('카드마다 활동·권하는 말, 모임 이름, 날씨 출처', async () => {
    await render(<Recommendations />);
    expect(await screen.findByText('동네 산책')).toBeTruthy();
    expect(screen.getByText(choir.say)).toBeTruthy();
    expect(screen.getByText('근처 모임: 토요 노래 교실')).toBeTruthy();
    expect(screen.getByText(WEATHER_CREDIT)).toBeTruthy();
    expect(mockFetch).toHaveBeenCalledWith('u_123');
  });

  it('카드를 누르면 그 번호의 상세로', async () => {
    await render(<Recommendations />);
    await fireEvent.press(await screen.findByLabelText(`노래 교실. ${choir.say}`));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/senior/recommendations/[index]', params: { index: '1' } });
    expect(recommendationAt(1)).toEqual(choir);
  });

  it('읽어 주기 → 읽는 중에 누르면 멈춤', async () => {
    await render(<Recommendations />);
    await fireEvent.press(await screen.findByLabelText('🔊 읽어 주기'));
    expect(mockSpeak).toHaveBeenCalledWith(listSpeech([walk, choir]), SPEECH_RATE);
    await fireEvent.press(screen.getByLabelText('그만 읽기'));
    expect(mockStop).toHaveBeenCalled();
    expect(screen.getByLabelText('🔊 읽어 주기')).toBeTruthy();
  });

  it('추천이 없으면 안내', async () => {
    mockFetch.mockResolvedValue([]);
    await render(<Recommendations />);
    expect(await screen.findByText(NO_RECOMMENDATIONS)).toBeTruthy();
  });

  it('못 받으면 다시 불러오기', async () => {
    mockFetch.mockRejectedValueOnce(new Error('x'));
    await render(<Recommendations />);
    await fireEvent.press(await screen.findByText('다시 불러오기'));
    expect(await screen.findByText('동네 산책')).toBeTruthy();
  });
});

describe('추천 상세', () => {
  it('모임 안내·자리·돈 이야기 안내를 B가 준 그대로', async () => {
    rememberRecommendations([walk, choir]);
    mockParams = { index: '1' };
    await render(<RecommendationDetail />);
    expect(screen.getByText(choir.meetupSay!)).toBeTruthy();
    expect(screen.getByText('역삼문화센터 · 자리 4개 남음')).toBeTruthy();
    expect(screen.getByText(choir.notice!)).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('🔊 읽어 주기'));
    expect(mockSpeak).toHaveBeenCalledWith(choir.speech, SPEECH_RATE);
  });

  it('할 일로 적어 두기 → 이름·종류를 채운 손으로 추가', async () => {
    rememberRecommendations([walk, choir]);
    mockParams = { index: '1' };
    await render(<RecommendationDetail />);
    await fireEvent.press(screen.getByLabelText('할 일로 적어 두기'));
    expect(mockPush).toHaveBeenCalledWith({
      pathname: '/senior/todos/new',
      params: { title: '토요 노래 교실', kind: 'appointment' },
    });
  });

  it('목록 없이 바로 열면 다시 열라고', async () => {
    mockParams = { index: '0' };
    await render(<RecommendationDetail />);
    expect(screen.getByText(RECOMMENDATION_GONE)).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('오늘의 추천'));
    expect(mockReplace).toHaveBeenCalledWith('/senior/recommendations');
  });
});
