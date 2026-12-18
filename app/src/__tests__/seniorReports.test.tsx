import { fireEvent, render, screen } from '@testing-library/react-native';

import { fetchSeniorReport, type SeniorReport, type SeniorReportSummary } from '@/api/b';
import { Api } from '@/api/config';
import SeniorReportScreen from '@/app/senior/reports/[id]';
import SeniorLatestReport from '@/app/senior/(tabs)/reports';
import SeniorPastReports from '@/app/senior/reports/past';
import { SeniorReportView } from '@/components/SeniorReportView';
import {
  listSpeech,
  NO_REPORTS,
  REPORT_GONE,
  reportDayShort,
  reportDayTitle,
  reportSpeech,
  seniorSections,
  SHARE_CHECKING,
  SHARE_UNKNOWN,
  shareSpeech,
} from '@/lib/seniorReport';
import { SPEECH_RATE } from '@/lib/talk';

const TODAY = '2026-12-09';

const mockPush = jest.fn();
const mockBack = jest.fn();
let mockParams: Record<string, string> = {};
jest.mock('expo-router', () => {
  const React = jest.requireActual('react');
  return {
    Stack: { Screen: () => null },
    router: { push: (...a: unknown[]) => mockPush(...a), back: () => mockBack(), canGoBack: () => true },
    useLocalSearchParams: () => mockParams,
    useFocusEffect: (run: () => void | (() => void)) => React.useEffect(run, [run]),
  };
});

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View };
});

jest.mock('@/lib/speech', () => ({ ...jest.requireActual('@/lib/speech'), todayIn: () => '2026-12-09' }));

const mockSpeak = jest.fn((_text: string, _rate: number) => new Promise<void>(() => {})); // 읽는 중으로 둠
jest.mock('@/voice/speaker', () => ({
  speak: (text: string, rate: number) => mockSpeak(text, rate),
  stopSpeaking: () => {},
}));

const mockList = jest.fn<Promise<SeniorReportSummary[]>, [string]>();
const mockDetail = jest.fn<Promise<SeniorReport | null>, [string, string]>();
jest.mock('@/api/b', () => ({
  ...jest.requireActual('@/api/b'),
  fetchSeniorReports: (u: string) => mockList(u),
  fetchSeniorReport: (u: string, id: string) => mockDetail(u, id),
}));

const SCHEDULE = '오후에 치과에 다녀오셨고, 혈압약도 잘 챙겨 드셨어요.';
const HEALTH = '무릎이 조금 쑤신다고 하셔서 집에서 쉬셨어요.';
const MOOD = '손주 시험 이야기를 하시며 즐거워하셨어요.';

const dec8: SeniorReport = {
  reportId: 'r_8',
  date: '2026-12-08',
  brief: 'AI와 여섯 번 이야기를 나누셨어요.',
  sections: { schedule: SCHEDULE, health: HEALTH, mood: MOOD },
  completedTodos: 2,
  shared: { schedule: 'delivered', health: 'private', mood: 'delivered' },
  guardianLabel: '따님',
};
const summary = (date: string, brief = `${date} 요약`): SeniorReportSummary => ({
  reportId: `r_${date}`,
  date,
  brief,
});

beforeEach(() => {
  mockList.mockReset().mockResolvedValue([summary('2026-12-08', dec8.brief), summary('2026-12-07')]);
  mockDetail.mockReset().mockResolvedValue(dec8);
  mockPush.mockReset();
  mockBack.mockReset();
  mockSpeak.mockClear();
  mockParams = {};
});

describe('B GET /senior/reports', () => {
  const realFetch = globalThis.fetch;
  afterEach(() => {
    globalThis.fetch = realFetch;
  });
  const actual = () => jest.requireActual<typeof import('@/api/b')>('@/api/b');
  const respond = (status: number, body: unknown) =>
    jest.fn().mockResolvedValue({ ok: status < 400, status, json: async () => body });

  it('상세를 앱 모양으로 바꿈, mood_level은 받지 않음', async () => {
    globalThis.fetch = respond(200, {
      report_id: 'r_8', date: '2026-12-08', brief: 'b', sections: { health: 'h' }, completed_todos: null,
      shared: { schedule: 'private', health: 'pending', mood: 'private' }, guardian_label: '따님', mood_level: 'low',
    });
    const r = await actual().fetchSeniorReport('u_123', 'r_8');
    expect((globalThis.fetch as jest.Mock).mock.calls[0][0]).toBe(`${Api.report}/senior/reports/r_8?user_id=u_123`);
    expect(r).toEqual({
      reportId: 'r_8', date: '2026-12-08', brief: 'b', sections: { health: 'h' }, completedTodos: null,
      shared: { schedule: 'private', health: 'pending', mood: 'private' }, guardianLabel: '따님',
    });
    expect(fetchSeniorReport).toBeDefined();
  });

  it('보호자가 없으면 shared·guardianLabel 모두 null', async () => {
    globalThis.fetch = respond(200, {
      report_id: 'r_1', date: '2026-12-08', brief: 'b', sections: {}, completed_todos: 0, shared: null, guardian_label: null,
    });
    expect(await actual().fetchSeniorReport('u_123', 'r_1')).toMatchObject({ shared: null, guardianLabel: null });
  });

  it('없는 요약은 null, 경로가 없는 404는 오류', async () => {
    globalThis.fetch = respond(404, { error: { code: 'NOT_FOUND', message: '없음' } });
    expect(await actual().fetchSeniorReport('u_123', 'r_x')).toBeNull();
    globalThis.fetch = respond(404, { error: { code: 'ROUTE_NOT_FOUND', message: '없는 경로' } });
    await expect(actual().fetchSeniorReport('u_123', 'r_x')).rejects.toThrow();
  });

  it('모르는 공유 상태는 나만 봐요로 (B API가 바뀌어도 화면이 깨지지 않게)', async () => {
    globalThis.fetch = respond(200, {
      report_id: 'r_1', date: '2026-12-08', brief: 'b', sections: { schedule: 's' }, completed_todos: null,
      shared: { schedule: 'scheduled', mood: 'delivered' }, guardian_label: '따님',
    });
    expect((await actual().fetchSeniorReport('u_123', 'r_1'))?.shared).toEqual({ schedule: 'private', mood: 'delivered' });
  });

  it('목록은 날짜 + brief', async () => {
    globalThis.fetch = respond(200, { reports: [{ report_id: 'r_8', date: '2026-12-08', brief: 'b' }] });
    expect(await actual().fetchSeniorReports('u_123')).toEqual([{ reportId: 'r_8', date: '2026-12-08', brief: 'b' }]);
    expect((globalThis.fetch as jest.Mock).mock.calls[0][0]).toBe(`${Api.report}/senior/reports?user_id=u_123`);
  });
});

describe('규칙', () => {
  it('날짜는 "오늘"·"어제"로 바꾸지 않고, 해가 다르면 연도', () => {
    expect(reportDayTitle('2026-12-08', TODAY)).toBe('12월 8일 화요일');
    expect(reportDayTitle(TODAY, TODAY)).toBe('12월 9일 수요일');
    expect(reportDayShort('2026-12-08', TODAY)).toBe('12월 8일 (화)');
    expect(reportDayShort('2025-12-31', TODAY)).toBe('2025년 12월 31일 (수)');
  });

  it('칸은 한 일 → 몸 → 기분, 공유 범위로 거르지 않고 칸마다 공유 표시', () => {
    expect(seniorSections(dec8)).toEqual([
      { key: 'schedule', title: '한 일', lines: [SCHEDULE, '끝낸 할 일 2개'], share: '따님에게도 보였어요', shareState: 'delivered', levelOnly: false },
      { key: 'health', title: '몸', lines: [HEALTH], share: '나만 봐요', shareState: 'private', levelOnly: false },
      { key: 'mood', title: '기분', lines: [MOOD], share: '따님에게도 보였어요', shareState: 'delivered', levelOnly: false },
    ]);
  });

  it('빈 칸은 빼고, 끝낸 할 일이 0이면 줄이 없음', () => {
    const r = { ...dec8, sections: { mood: MOOD }, completedTodos: 0 };
    expect(seniorSections(r).map((s) => s.key)).toEqual(['mood']);
    expect(seniorSections({ ...r, sections: {}, completedTodos: 3 })[0].lines).toEqual(['끝낸 할 일 3개']);
  });

  it('기분 문장이 없어도 기분을 공유했으면 정도만 갔다고 알림 (값은 안 보임)', () => {
    const noMoodText = { ...dec8, sections: { schedule: SCHEDULE } };
    const mood = seniorSections(noMoodText).find((s) => s.key === 'mood');
    expect(mood).toEqual({
      key: 'mood', title: '기분', lines: [], share: '기분 정도만 따님에게도 보였어요', shareState: 'delivered', levelOnly: true,
    });
    const pending = seniorSections({ ...noMoodText, shared: { ...dec8.shared, mood: 'pending' } });
    expect(pending.find((s) => s.key === 'mood')?.share).toBe('기분 정도만 따님에게 갈 거예요');
    // 공유 안 했거나 보호자가 없으면 기분 칸 없음
    expect(seniorSections({ ...noMoodText, shared: { ...dec8.shared, mood: 'private' } }).map((s) => s.key)).toEqual(['schedule']);
    expect(seniorSections({ ...noMoodText, shared: null }).map((s) => s.key)).toEqual(['schedule']);
    // 읽어 주기: 빈 "기분." 없이 공유 묶음에서 "기분 정도"
    expect(reportSpeech(noMoodText, TODAY)).toBe(
      `12월 8일 화요일 하루. ${dec8.brief} 한 일. ${SCHEDULE} 끝낸 할 일 2개. 한 일과 기분 정도는 따님에게도 보였어요.`,
    );
  });

  it('공유 상태를 확인하지 못하면 읽어 주기에서 공유 표시 대신 확인하지 못했다고', () => {
    expect(reportSpeech(dec8, TODAY, SHARE_UNKNOWN)).toBe(
      `12월 8일 화요일 하루. ${dec8.brief} 한 일. ${SCHEDULE} 끝낸 할 일 2개. 몸. ${HEALTH} 기분. ${MOOD} ${SHARE_UNKNOWN}`,
    );
  });

  it('보호자가 아직 안 받았으면 "갈 거예요", 보호자가 없으면 표시 없음, 상태를 모르면 나만 봐요', () => {
    const pending = seniorSections({ ...dec8, shared: { schedule: 'pending', health: 'private', mood: 'pending' } });
    expect(pending[0].share).toBe('따님에게 갈 거예요');
    expect(seniorSections({ ...dec8, shared: null, guardianLabel: null }).map((s) => s.share)).toEqual([null, null, null]);
    expect(seniorSections({ ...dec8, shared: { schedule: 'delivered' } })[1].share).toBe('나만 봐요');
    expect(seniorSections({ ...dec8, guardianLabel: null })[0].share).toBe('가족에게도 보였어요');
  });

  it('공유 표시는 소리로 묶어서 한 번', () => {
    expect(shareSpeech(seniorSections(dec8), dec8)).toBe('한 일과 기분은 따님에게도 보였어요. 몸 이야기는 나만 봐요.');
    const all = { ...dec8, shared: { schedule: 'pending', health: 'pending', mood: 'pending' } } as SeniorReport;
    expect(shareSpeech(seniorSections(all), all)).toBe('한 일, 몸 이야기와 기분은 따님에게 갈 거예요.');
    expect(shareSpeech(seniorSections({ ...dec8, shared: null }), dec8)).toBe('');
  });

  it('R1 읽어 주기: 날짜 → brief → 칸마다 제목과 문장 → 공유 표시', () => {
    expect(reportSpeech(dec8, TODAY)).toBe(
      `12월 8일 화요일 하루. ${dec8.brief} 한 일. ${SCHEDULE} 끝낸 할 일 2개. 몸. ${HEALTH} 기분. ${MOOD} ` +
        '한 일과 기분은 따님에게도 보였어요. 몸 이야기는 나만 봐요.',
    );
  });

  it('R2 읽어 주기: 다섯 개까지, 더 있으면 안내', () => {
    expect(listSpeech([summary('2026-12-08', '여섯 번.'), summary('2026-12-07', '세 번')], TODAY)).toBe(
      '최근 요약은 두 개예요. 12월 8일, 여섯 번. 12월 7일, 세 번.',
    );
    const seven = ['08', '07', '06', '05', '04', '03', '02'].map((d) => summary(`2026-12-${d}`, 'b.'));
    const said = listSpeech(seven, TODAY);
    expect(said.startsWith('최근 요약 다섯 개를 읽어 드릴게요. 12월 8일, b.')).toBe(true);
    expect(said).toContain('12월 4일, b.');
    expect(said).not.toContain('12월 3일');
    expect(said.endsWith('더 들으시려면 듣고 싶은 날을 눌러 주세요.')).toBe(true);
    expect(listSpeech([], TODAY)).toBe(NO_REPORTS);
  });
});

describe('R1 가장 최근 하루', () => {
  it('가장 최근 요약을 열어 모든 칸과 공유 표시를 보여 줌, 기분 수준은 없음', async () => {
    await render(<SeniorLatestReport />);
    expect(await screen.findByText(dec8.brief)).toBeTruthy();
    expect(mockDetail).toHaveBeenCalledWith(Api.demoSeniorId, 'r_2026-12-08');
    for (const t of [SCHEDULE, HEALTH, MOOD, '끝낸 할 일 2개', '나만 봐요']) expect(screen.getByText(t)).toBeTruthy();
    expect(screen.getAllByText('따님에게도 보였어요')).toHaveLength(2);
    expect(screen.queryByText(/가라앉|좋으셨어요|평소 같으셨어요/)).toBeNull();
  });

  it('읽어 주기는 R1 전체를 천천히', async () => {
    await render(<SeniorLatestReport />);
    await fireEvent.press(await screen.findByLabelText('🔊 읽어 주기'));
    expect(mockSpeak).toHaveBeenCalledWith(reportSpeech(dec8, TODAY), SPEECH_RATE);
    expect(screen.getByLabelText('그만 읽기')).toBeTruthy();
  });

  it('지난 요약 보기 → R2', async () => {
    await render(<SeniorLatestReport />);
    await fireEvent.press(await screen.findByLabelText('지난 요약 보기'));
    expect(mockPush).toHaveBeenCalledWith('/senior/reports/past');
  });

  it('요약이 하나도 없으면 안내 한 줄과 홈으로', async () => {
    mockList.mockResolvedValue([]);
    await render(<SeniorLatestReport />);
    expect(await screen.findByText(NO_REPORTS)).toBeTruthy();
    expect(mockDetail).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByLabelText('홈으로'));
    expect(mockBack).toHaveBeenCalled();
  });

  it('보호자가 없으면 공유 표시 줄이 없음', async () => {
    mockDetail.mockResolvedValue({ ...dec8, shared: null, guardianLabel: null });
    await render(<SeniorLatestReport />);
    expect(await screen.findByText(HEALTH)).toBeTruthy();
    expect(screen.queryByText(/보였어요|나만 봐요|갈 거예요/)).toBeNull();
  });

  it('다시 불러오기가 실패했으면 본문은 두고 예전 공유 표시 대신 확인하지 못했다고 + 다시 불러오기', async () => {
    const retry = jest.fn();
    await render(<SeniorReportView report={dec8} onRetry={retry} />);
    for (const t of [dec8.brief, SCHEDULE, HEALTH, MOOD, SHARE_UNKNOWN]) expect(screen.getByText(t)).toBeTruthy();
    expect(screen.queryByText(/보였어요|나만 봐요|갈 거예요/)).toBeNull();
    await fireEvent.press(screen.getByLabelText('다시 불러오기'));
    expect(retry).toHaveBeenCalled();
    await fireEvent.press(screen.getByLabelText('🔊 읽어 주기'));
    expect(mockSpeak).toHaveBeenCalledWith(reportSpeech(dec8, TODAY, SHARE_UNKNOWN), SPEECH_RATE);
  });

  it('다시 받는 중에는 예전 공유 표시를 보여 주거나 읽지 않고 확인하고 있다고', async () => {
    await render(<SeniorReportView report={dec8} checking />);
    for (const t of [dec8.brief, SCHEDULE, HEALTH, MOOD, SHARE_CHECKING]) expect(screen.getByText(t)).toBeTruthy();
    expect(screen.queryByText(/보였어요|나만 봐요|갈 거예요/)).toBeNull();
    expect(screen.queryByLabelText('다시 불러오기')).toBeNull();
    await fireEvent.press(screen.getByLabelText('🔊 읽어 주기'));
    expect(mockSpeak).toHaveBeenCalledWith(reportSpeech(dec8, TODAY, SHARE_CHECKING), SPEECH_RATE);
    expect(reportSpeech(dec8, TODAY, SHARE_CHECKING)).toMatch(new RegExp(`${SHARE_CHECKING}$`));
  });

  it('불러오기 실패 → 다시 불러오기', async () => {
    mockList.mockRejectedValueOnce(new Error('down'));
    await render(<SeniorLatestReport />);
    await fireEvent.press(await screen.findByLabelText('다시 불러오기'));
    expect(await screen.findByText(dec8.brief)).toBeTruthy();
  });
});

describe('R1 가장 최근 하루 (요약이 사이에 없어짐)', () => {
  it('가장 최근 것을 못 찾으면 그다음 것을 엶', async () => {
    mockDetail.mockImplementation(async (_u, id) => (id === 'r_2026-12-08' ? null : { ...dec8, brief: '그다음 요약' }));
    await render(<SeniorLatestReport />);
    expect(await screen.findByText('그다음 요약')).toBeTruthy();
  });

  it('목록은 있는데 하나도 못 찾으면 "없어요"가 아니라 못 찾았다고', async () => {
    mockDetail.mockResolvedValue(null);
    await render(<SeniorLatestReport />);
    expect(await screen.findByText(REPORT_GONE)).toBeTruthy();
    expect(screen.queryByText(NO_REPORTS)).toBeNull();
    await fireEvent.press(screen.getByLabelText('지난 요약 보기')); // 지난 요약으로는 갈 수 있음
    expect(mockPush).toHaveBeenCalledWith('/senior/reports/past');
  });
});

describe('R1 그날', () => {
  it('id가 없으면 묻지 않고 못 찾았다고', async () => {
    await render(<SeniorReportScreen />);
    expect(await screen.findByText(REPORT_GONE)).toBeTruthy();
    expect(mockDetail).not.toHaveBeenCalled();
  });

  it('파라미터의 요약을 보여 줌', async () => {
    mockParams = { id: 'r_8' };
    await render(<SeniorReportScreen />);
    expect(await screen.findByText(MOOD)).toBeTruthy();
    expect(mockDetail).toHaveBeenCalledWith(Api.demoSeniorId, 'r_8');
  });

  it('없는 요약이면 안내', async () => {
    mockParams = { id: 'r_x' };
    mockDetail.mockResolvedValue(null);
    await render(<SeniorReportScreen />);
    expect(await screen.findByText(REPORT_GONE)).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('지난 요약'));
    expect(mockBack).toHaveBeenCalled();
  });
});

describe('R2 지난 요약 목록', () => {
  it('날짜 + brief, 누르면 그날의 R1', async () => {
    await render(<SeniorPastReports />);
    expect(await screen.findByText('12월 8일 (화)')).toBeTruthy();
    expect(screen.getByText('2026-12-07 요약')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('12월 7일 (월). 2026-12-07 요약'));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/senior/reports/[id]', params: { id: 'r_2026-12-07' } });
  });

  it('읽어 주기', async () => {
    await render(<SeniorPastReports />);
    await fireEvent.press(await screen.findByLabelText('🔊 읽어 주기'));
    expect(mockSpeak).toHaveBeenCalledWith(listSpeech(await mockList.mock.results[0].value, TODAY), SPEECH_RATE);
  });

  it('없으면 안내만', async () => {
    mockList.mockResolvedValue([]);
    await render(<SeniorPastReports />);
    expect(await screen.findByText(NO_REPORTS)).toBeTruthy();
    expect(screen.queryByLabelText('🔊 읽어 주기')).toBeNull();
  });
});
