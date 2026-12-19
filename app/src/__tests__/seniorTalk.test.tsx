import { act, fireEvent, render, renderHook, screen } from '@testing-library/react-native';
import { AccessibilityInfo, ScrollView } from 'react-native';

import type { SafetyChoice, TodoAnswer, TodoCard, TurnReply } from '@/api/companion';
import { ApiError } from '@/api/http';
import SeniorTalk from '@/app/senior/talk';
import {
  CHOICE_FAILED,
  CHOICE_REJECTED,
  DIDNT_HEAR,
  GUARDIAN_NO_NUMBER,
  MIC_DENIED,
  NOT_UNDERSTOOD,
  SEND_FAILED,
  SPEECH_RATE,
} from '@/lib/talk';
import { useTalk } from '@/lib/useTalk';
import type { Heard } from '@/voice/recognizer';

jest.mock('react-native-safe-area-context', () => {
  const { View } = jest.requireActual('react-native');
  return { SafeAreaView: View, useSafeAreaInsets: () => ({ top: 0, right: 0, bottom: 0, left: 0 }) };
});

// 기기 STT: 테스트가 듣기 결과를 직접 정함
type FakeListening = { finish: (h: Heard) => void; partial: (t: string) => void; stop: jest.Mock; cancel: jest.Mock };
let mockListens: FakeListening[] = [];
jest.mock('@/voice/recognizer', () => ({
  listen: ({ onPartial }: { onPartial?: (t: string) => void } = {}) => {
    let finish: (h: Heard) => void = () => {};
    const result = new Promise<Heard>((r) => {
      finish = r;
    });
    const l = {
      finish,
      partial: (t: string) => onPartial?.(t),
      stop: jest.fn(),
      cancel: jest.fn(() => finish({ kind: 'cancelled' })),
    };
    mockListens.push(l);
    return { result, stop: l.stop, cancel: l.cancel };
  },
}));

// 기기 TTS: 바로 다 읽은 것으로
const mockSpeak = jest.fn((_text: string, _rate: number) => Promise.resolve());
const mockStopSpeaking = jest.fn();
jest.mock('@/voice/speaker', () => ({
  speak: (text: string, rate: number) => mockSpeak(text, rate),
  stopSpeaking: () => mockStopSpeaking(),
}));

const mockSendTurn = jest.fn<Promise<TurnReply>, [string, string, string, string | null]>();
const mockSendChoice = jest.fn<Promise<TurnReply | null>, [string, SafetyChoice, string]>();
const mockSendTodoAnswer = jest.fn<Promise<TurnReply | null>, [string, string, TodoAnswer, string]>();
jest.mock('@/api/companion', () => ({
  sendTurn: (userId: string, text: string, messageId: string, cardId: string | null) =>
    mockSendTurn(userId, text, messageId, cardId),
  sendChoice: (userId: string, choice: SafetyChoice, messageId: string) => mockSendChoice(userId, choice, messageId),
  sendTodoAnswer: (userId: string, cardId: string, answer: TodoAnswer, messageId: string) =>
    mockSendTodoAnswer(userId, cardId, answer, messageId),
}));

const mockPush = jest.fn();
jest.mock('expo-router', () => ({ router: { push: (...a: unknown[]) => mockPush(...a) } }));

const mockOpenDialer = jest.fn((_n: string | null) => Promise.resolve(null));
jest.mock('@/lib/call', () => ({ openDialer: (n: string | null) => mockOpenDialer(n) }));

function reply(over: Partial<TurnReply> = {}): TurnReply {
  return {
    reply: '손주가 와서 좋으셨겠어요.',
    handledBy: 'chat',
    conversationId: 'c_1',
    action: null,
    warning: null,
    todoCard: null,
    todoResult: null,
    ...over,
  };
}

beforeEach(() => {
  mockListens = [];
  mockSpeak.mockClear();
  mockStopSpeaking.mockClear();
  mockSendTurn.mockReset();
  mockSendChoice.mockReset();
  mockSendTodoAnswer.mockReset();
  mockPush.mockReset();
  mockOpenDialer.mockClear();
});

/** 말하기를 누르고 기기가 heard를 돌려줌 */
async function talk(heard: Heard) {
  await fireEvent.press(screen.getByRole('button', { name: '말하기' }));
  await act(async () => {
    mockListens[mockListens.length - 1].finish(heard);
  });
}

it('말하기 → 들은 글자를 A에 보내고 → 답을 글자로 보여 주고 천천히 읽음', async () => {
  mockSendTurn.mockResolvedValue(reply());
  await render(<SeniorTalk />);
  expect(screen.getByText('말하기를 누르고 말씀해 주세요')).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: '말하기' }));
  expect(screen.getByText('듣고 있어요…')).toBeTruthy();
  await act(async () => mockListens[0].partial('오늘 손주가'));
  expect(screen.getByText('오늘 손주가')).toBeTruthy(); // 말하는 중에 바로 보임
  await act(async () => mockListens[0].finish({ kind: 'text', text: '오늘 손주가 다녀갔어요' }));

  expect(mockSendTurn).toHaveBeenCalledWith('u_123', '오늘 손주가 다녀갔어요', expect.stringMatching(/^m_/), null);
  expect(screen.getByText('오늘 손주가 다녀갔어요')).toBeTruthy();
  expect(screen.getByText('손주가 와서 좋으셨겠어요.')).toBeTruthy();
  expect(mockSpeak).toHaveBeenCalledWith('손주가 와서 좋으셨겠어요.', SPEECH_RATE);
  expect(SPEECH_RATE).toBeLessThan(1); // 느린 속도 기본값 (#20)
  expect(screen.getByText('말하기를 누르고 말씀해 주세요')).toBeTruthy();
});

it('위로 올려 지난 말을 읽는 중에는 듣는 글자가 바뀌어도 맨 아래로 튀지 않고, 새 대화 줄이 생기면 내림', async () => {
  mockSendTurn.mockResolvedValue(reply());
  await render(<SeniorTalk />);
  const chat = screen.getByTestId('chat');
  const toEnd = jest.mocked(ScrollView.prototype.scrollToEnd);
  toEnd.mockClear();
  const resized = () => act(() => chat.props.onContentSizeChange(400, 2000));
  const scrolled = (y: number) =>
    act(() => chat.props.onScroll({ nativeEvent: { contentOffset: { y }, layoutMeasurement: { height: 600 }, contentSize: { height: 2000 } } }));

  await fireEvent.press(screen.getByRole('button', { name: '말하기' }));
  await scrolled(200); // 위로 올림
  await act(async () => mockListens[0].partial('오늘 손주가'));
  await resized();
  expect(toEnd).not.toHaveBeenCalled();

  await scrolled(1380); // 맨 아래 근처
  await act(async () => mockListens[0].partial('오늘 손주가 다녀'));
  await resized();
  expect(toEnd).toHaveBeenCalledTimes(1);

  await scrolled(200);
  await act(async () => mockListens[0].finish({ kind: 'text', text: '오늘 손주가 다녀갔어요' }));
  await resized();
  expect(toEnd).toHaveBeenCalledTimes(2); // 새 말이 생김
});

it('"다 말했어요"를 누르면 기기에 듣기를 끝내라고 함', async () => {
  await render(<SeniorTalk />);
  await fireEvent.press(screen.getByRole('button', { name: '말하기' }));
  await fireEvent.press(screen.getByRole('button', { name: '다 말했어요' }));
  expect(mockListens[0].stop).toHaveBeenCalled();
});

it('조용했으면 보내지 않고 "다시 말씀해 주세요"를 보여 주고 읽음', async () => {
  await render(<SeniorTalk />);
  await talk({ kind: 'silence' });
  expect(mockSendTurn).not.toHaveBeenCalled();
  expect(screen.getByText(DIDNT_HEAR)).toBeTruthy();
  expect(mockSpeak).toHaveBeenCalledWith(DIDNT_HEAR, SPEECH_RATE);
});

it('마이크 권한이 없으면 설정에서 켜 달라고 안내', async () => {
  await render(<SeniorTalk />);
  await talk({ kind: 'denied' });
  expect(screen.getByText(MIC_DENIED)).toBeTruthy();
});

it('A에 못 보내면 "다시 보내기" → 같은 message_id로 다시 보냄 (A가 두 번 처리하지 않게)', async () => {
  mockSendTurn.mockRejectedValueOnce(new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요'));
  mockSendTurn.mockResolvedValueOnce(reply());
  await render(<SeniorTalk />);
  await talk({ kind: 'text', text: '오늘 손주가 다녀갔어요' });
  expect(screen.getByText(SEND_FAILED)).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: '다시 보내기' }));
  expect(mockSendTurn).toHaveBeenCalledTimes(2);
  expect(mockSendTurn.mock.calls[1]).toEqual(mockSendTurn.mock.calls[0]);
  expect(screen.getByText('손주가 와서 좋으셨겠어요.')).toBeTruthy();
  expect(screen.queryByText(SEND_FAILED)).toBeNull();
  expect(screen.queryByRole('button', { name: '다시 보내기' })).toBeNull();
});

it('A가 400이면 다시 보내지 않고 다시 말씀해 달라고 함', async () => {
  mockSendTurn.mockRejectedValue(new ApiError(400, 'INVALID_REQUEST', 'text가 없거나 너무 깁니다'));
  await render(<SeniorTalk />);
  await talk({ kind: 'text', text: '…' });
  expect(screen.getByText(NOT_UNDERSTOOD)).toBeTruthy();
  expect(screen.queryByRole('button', { name: '다시 보내기' })).toBeNull();
});

it('A가 119를 걸어 달라고 하면 답을 다 읽은 뒤 전화 앱을 열고, 버튼을 남겨 둠', async () => {
  mockSendTurn.mockResolvedValue(reply({ reply: '119에 연결해 드릴게요.', handledBy: 'safety', action: 'call_119' }));
  await render(<SeniorTalk />);
  await talk({ kind: 'text', text: '119 불러 줘' });
  expect(mockSpeak).toHaveBeenCalledWith('119에 연결해 드릴게요.', SPEECH_RATE);
  expect(mockOpenDialer).toHaveBeenCalledWith('119');
  expect(mockSpeak.mock.invocationCallOrder[0]).toBeLessThan(mockOpenDialer.mock.invocationCallOrder[0]);

  await fireEvent.press(screen.getByRole('button', { name: '119에 전화하기' }));
  expect(mockOpenDialer).toHaveBeenCalledTimes(2);
});

it('보호자 전화는 번호를 아직 몰라서 전화 앱을 열지 않고 안내', async () => {
  mockSendTurn.mockResolvedValue(
    reply({ reply: '보호자분께 전화 연결해 드릴게요.', handledBy: 'safety', action: 'call_guardian' }),
  );
  await render(<SeniorTalk />);
  await talk({ kind: 'text', text: '딸한테' });
  expect(mockOpenDialer).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByRole('button', { name: '보호자분께 전화하기' }));
  expect(mockOpenDialer).not.toHaveBeenCalled();
  expect(screen.getByText(GUARDIAN_NO_NUMBER)).toBeTruthy();
});

it('"다시 듣기"는 마지막 답을 다시 읽음', async () => {
  mockSendTurn.mockResolvedValue(reply());
  await render(<SeniorTalk />);
  expect(screen.queryByRole('button', { name: '다시 듣기' })).toBeNull();
  await talk({ kind: 'text', text: '오늘 손주가 다녀갔어요' });
  await fireEvent.press(screen.getByRole('button', { name: '다시 듣기' }));
  expect(mockSpeak).toHaveBeenCalledTimes(2);
  expect(mockSpeak).toHaveBeenLastCalledWith('손주가 와서 좋으셨겠어요.', SPEECH_RATE);
});

it('읽는 중에 말하기를 누르면 읽기를 멈추고 바로 들음', async () => {
  let doneSpeaking: () => void = () => {};
  mockSpeak.mockImplementationOnce(() => new Promise<void>((r) => (doneSpeaking = r)));
  mockSendTurn.mockResolvedValue(reply());
  await render(<SeniorTalk />);
  await talk({ kind: 'text', text: '오늘 손주가 다녀갔어요' });
  expect(screen.getByText('말하고 있어요…')).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: '말하기' }));
  expect(mockStopSpeaking).toHaveBeenCalled();
  expect(mockListens).toHaveLength(2);
  await act(async () => doneSpeaking());
  // 앞 읽기가 늦게 끝나도 듣는 중 표시를 지우지 않음
  expect(screen.getByText('듣고 있어요…')).toBeTruthy();
});

it('119 답을 읽는 중에 말하기를 눌러도 119 버튼은 남음 (A는 action을 한 번만 보냄)', async () => {
  let doneSpeaking: () => void = () => {};
  mockSpeak.mockImplementationOnce(() => new Promise<void>((r) => (doneSpeaking = r)));
  mockSendTurn.mockResolvedValueOnce(
    reply({ reply: '119에 연결해 드릴게요.', handledBy: 'safety', action: 'call_119' }),
  );
  await render(<SeniorTalk />);
  await talk({ kind: 'text', text: '119 불러 줘' });

  await fireEvent.press(screen.getByRole('button', { name: '말하기' }));
  await act(async () => doneSpeaking());
  // 끝까지 듣지 않았으니 전화 앱은 열지 않지만, 버튼으로 걸 수 있어야 함
  expect(mockOpenDialer).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByRole('button', { name: '119에 전화하기' }));
  expect(mockOpenDialer).toHaveBeenCalledWith('119');

  // A의 다음 답에 action이 없으면 그때 버튼이 사라짐
  mockSendTurn.mockResolvedValueOnce(reply());
  await act(async () => mockListens[1].finish({ kind: 'text', text: '괜찮아졌어요' }));
  expect(screen.queryByRole('button', { name: '119에 전화하기' })).toBeNull();
});

it('화면을 떠나면 듣기와 읽기를 멈춤', async () => {
  const view = await render(<SeniorTalk />);
  await fireEvent.press(screen.getByRole('button', { name: '말하기' }));
  await view.unmount();
  expect(mockListens[0].cancel).toHaveBeenCalled();
  expect(mockStopSpeaking).toHaveBeenCalled();
});

it('손이 떨려 말하기가 두 번 눌려도 한 번만 듣고 한 번만 보냄 (다른 message_id로 두 번 가지 않게)', async () => {
  mockSendTurn.mockResolvedValue(reply());
  const { result } = await renderHook(() => useTalk('u_123'));
  const start = result.current.startListening; // 다시 그리기 전의 같은 함수로 두 번
  await act(async () => {
    void start();
    void start();
  });
  expect(mockListens).toHaveLength(1);
  await act(async () => mockListens[0].finish({ kind: 'text', text: '119 불러 줘' }));
  expect(mockSendTurn).toHaveBeenCalledTimes(1);
});

it('답을 기다리는 중에는 다시 보내기·말하기가 겹치지 않음', async () => {
  let answer: (r: TurnReply) => void = () => {};
  mockSendTurn.mockRejectedValueOnce(new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요'));
  mockSendTurn.mockImplementationOnce(() => new Promise<TurnReply>((r) => (answer = r)));
  const { result } = await renderHook(() => useTalk('u_123'));
  await act(async () => {
    void result.current.startListening();
  });
  await act(async () => mockListens[0].finish({ kind: 'text', text: '손주가 왔어요' }));
  const resend = result.current.resend;
  await act(async () => {
    void resend();
    void resend();
    void result.current.startListening();
  });
  expect(mockSendTurn).toHaveBeenCalledTimes(2);
  expect(mockListens).toHaveLength(1);
  await act(async () => answer(reply()));
  expect(result.current.phase).toBe('idle');
});

it('답은 TTS로만 읽고 화면 읽기 도구에는 보내지 않음 (두 목소리가 겹치지 않게)', async () => {
  const announce = jest.spyOn(AccessibilityInfo, 'announceForAccessibility');
  mockSendTurn.mockResolvedValue(reply());
  await render(<SeniorTalk />);
  await talk({ kind: 'text', text: '오늘 손주가 다녀갔어요' });
  expect(mockSpeak).toHaveBeenCalled();
  expect(announce).not.toHaveBeenCalled();
  announce.mockRestore();
});

const FRAUD_WARNING = reply({
  reply: '잠깐만요. 가족이라며 돈을 보내 달라는 연락은 사기일 수 있어요. 가족에게 확인해 보실래요?',
  handledBy: 'safety',
  warning: { type: 'fraud', choices: ['guardian_check_requested', 'guardian_call_requested', 'dismissed'] },
});
const FALL_WARNING = reply({
  reply: '많이 다치셨어요? 119에 연결해 드릴까요, 보호자분께 전화해 드릴까요?',
  handledBy: 'safety',
  warning: { type: 'emergency', choices: ['call_119_requested', 'guardian_call_requested', 'dismissed'] },
});
const CALLING_119 = reply({ reply: '119에 연결해 드릴게요.', handledBy: 'safety', action: 'call_119' });

describe('위험 경고 화면 (#27)', () => {
  it('사기 경고면 경고 화면과 버튼이 뜨고 소리로도 읽음, 버튼으로 고르면 닫힘', async () => {
    mockSendTurn.mockResolvedValueOnce(reply()).mockResolvedValueOnce(FRAUD_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '오늘 손주가 다녀갔어요' });
    await talk({ kind: 'text', text: '아들이라는데 돈 보내 달래' });

    expect(screen.getByText('잠깐만요, 확인이 필요해요')).toBeTruthy();
    expect(screen.getAllByText(FRAUD_WARNING.reply).length).toBeGreaterThan(0);
    expect(mockSpeak).toHaveBeenLastCalledWith(FRAUD_WARNING.reply, SPEECH_RATE); // 음성 안내 동시
    expect(screen.getByRole('button', { name: '말하기' })).toBeTruthy(); // 말로도 대답 가능

    const ok = '잘 생각하셨어요. 확인하기 전에는 보내지 마세요.';
    mockSendChoice.mockResolvedValueOnce(reply({ reply: ok, handledBy: 'safety' }));
    await fireEvent.press(screen.getByRole('button', { name: '가족에게 확인해 볼게요' }));
    expect(mockSendChoice).toHaveBeenCalledWith('u_123', 'guardian_check_requested', expect.stringMatching(/^m_/));
    expect(screen.queryByText('잠깐만요, 확인이 필요해요')).toBeNull();
    expect(screen.getByText('가족에게 확인해 볼게요')).toBeTruthy(); // 대화에 어르신이 고른 것
    expect(mockSpeak).toHaveBeenLastCalledWith(ok, SPEECH_RATE);
    expect(mockOpenDialer).not.toHaveBeenCalled();
  });

  it('응급 경고에서 119를 누르면 A의 답을 읽은 뒤 전화 앱을 엶', async () => {
    mockSendTurn.mockResolvedValueOnce(FALL_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });
    expect(screen.getByText('도움이 필요하세요?')).toBeTruthy();

    mockSendChoice.mockResolvedValueOnce(CALLING_119);
    await fireEvent.press(screen.getByRole('button', { name: '119에 전화해 주세요' }));
    expect(mockOpenDialer).toHaveBeenCalledWith('119');
    expect(mockSpeak.mock.invocationCallOrder.at(-1)!).toBeLessThan(mockOpenDialer.mock.invocationCallOrder[0]);
    expect(screen.getByRole('button', { name: '119에 전화하기' })).toBeTruthy(); // 다시 걸 수 있게
  });

  it('119 버튼을 A에 못 보내도 전화 앱은 바로 열고, 다시 누르면 같은 message_id로', async () => {
    mockSendTurn.mockResolvedValueOnce(FALL_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });

    mockSendChoice.mockRejectedValueOnce(new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요'));
    await fireEvent.press(screen.getByRole('button', { name: '119에 전화해 주세요' }));
    expect(mockOpenDialer).toHaveBeenCalledWith('119');
    expect(screen.getByText('도움이 필요하세요?')).toBeTruthy(); // 경고 화면은 남음

    mockSendChoice.mockResolvedValueOnce(CALLING_119);
    await fireEvent.press(screen.getByRole('button', { name: '119에 전화해 주세요' }));
    expect(mockSendChoice.mock.calls[1][2]).toBe(mockSendChoice.mock.calls[0][2]);
  });

  it('괜찮아요를 A에 못 보내면 다시 눌러 달라고 함', async () => {
    mockSendTurn.mockResolvedValueOnce(FALL_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });
    mockSendChoice.mockRejectedValueOnce(new ApiError(503, 'HTTP_ERROR', 'x'));
    await fireEvent.press(screen.getByRole('button', { name: '괜찮아요' }));
    expect(screen.getByText(CHOICE_FAILED)).toBeTruthy();
    expect(mockOpenDialer).not.toHaveBeenCalled();
    expect(screen.getByText('도움이 필요하세요?')).toBeTruthy();
  });

  it('기다리는 경고가 없으면(이미 말로 고름) 경고 화면을 닫음', async () => {
    mockSendTurn.mockResolvedValueOnce(FALL_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });
    mockSendChoice.mockResolvedValueOnce(null);
    await fireEvent.press(screen.getByRole('button', { name: '괜찮아요' }));
    expect(screen.queryByText('도움이 필요하세요?')).toBeNull();
    expect(mockOpenDialer).not.toHaveBeenCalled();
  });

  it('말로 대답해서 A가 경고를 비우면 경고 화면이 닫힘', async () => {
    mockSendTurn
      .mockResolvedValueOnce(FALL_WARNING)
      .mockResolvedValueOnce(reply({ reply: '다행이에요.', handledBy: 'safety' }));
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });
    await talk({ kind: 'text', text: '괜찮아졌어' });
    expect(screen.queryByText('도움이 필요하세요?')).toBeNull();
    expect(screen.getByText('다행이에요.')).toBeTruthy();
  });

  it('경고 중에 다른 말을 해도 경고 말은 그대로, 그 대답은 아래 대화에 보임', async () => {
    mockSendTurn
      .mockResolvedValueOnce(FRAUD_WARNING)
      .mockResolvedValueOnce({ ...reply({ reply: '날씨가 좋네요.' }), warning: FRAUD_WARNING.warning });
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '아들이라는데 돈 보내 달래' });
    await talk({ kind: 'text', text: '오늘 날씨 좋네' });
    expect(screen.getByText('잠깐만요, 확인이 필요해요')).toBeTruthy();
    // 경고 말은 경고 카드 안에 그대로 있고(말풍선으로 또 쌓지 않음), 말벗 답은 대화에 보임
    expect(screen.getAllByText(FRAUD_WARNING.reply)).toHaveLength(1);
    expect(screen.getByText('날씨가 좋네요.')).toBeTruthy();
  });

  it('같은 경고가 다시 오면 지난 경고 말풍선은 대화에 남기고, 이번 경고 말만 카드로 옮김', async () => {
    mockSendTurn
      .mockResolvedValueOnce(FRAUD_WARNING)
      .mockResolvedValueOnce(reply({ reply: '다행이에요.', handledBy: 'safety' }))
      .mockResolvedValueOnce(FRAUD_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '아들이라는데 돈 보내 달래' });
    await talk({ kind: 'text', text: '아니야 괜찮아' });
    await talk({ kind: 'text', text: '또 돈 보내 달래' });
    expect(screen.getByText('잠깐만요, 확인이 필요해요')).toBeTruthy();
    expect(screen.getAllByText(FRAUD_WARNING.reply)).toHaveLength(2); // 지난 말풍선 + 경고 카드
  });

  it('다시 누른 버튼은 대화에 또 쌓지 않음', async () => {
    mockSendTurn.mockResolvedValueOnce(FALL_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });
    mockSendChoice.mockRejectedValueOnce(new ApiError(503, 'HTTP_ERROR', 'x'));
    await fireEvent.press(screen.getByRole('button', { name: '괜찮아요' }));
    mockSendChoice.mockResolvedValueOnce(reply({ reply: '다행이에요.', handledBy: 'safety' }));
    await fireEvent.press(screen.getByRole('button', { name: '괜찮아요' }));
    expect(screen.getAllByText('괜찮아요')).toHaveLength(1); // 대화에 한 번 (버튼은 닫힘)
  });

  it('A가 버튼을 받지 않으면(4xx) 다시 누르라고 하지 않고 말로 대답해 달라고 함', async () => {
    mockSendTurn.mockResolvedValueOnce(FALL_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });
    mockSendChoice.mockRejectedValueOnce(new ApiError(400, 'INVALID_REQUEST', 'x'));
    await fireEvent.press(screen.getByRole('button', { name: '괜찮아요' }));
    expect(screen.getByText(CHOICE_REJECTED)).toBeTruthy();
    expect(screen.queryByText(CHOICE_FAILED)).toBeNull();
    mockSendChoice.mockResolvedValueOnce(null);
    await fireEvent.press(screen.getByRole('button', { name: '괜찮아요' }));
    expect(mockSendChoice.mock.calls[1][2]).not.toBe(mockSendChoice.mock.calls[0][2]); // 같은 요청을 되풀이하지 않음
  });

  it('못 보낸 버튼 뒤에 말로 대답하면, 다음 경고의 버튼은 새 message_id로 (지난 답을 돌려받지 않게)', async () => {
    mockSendTurn
      .mockResolvedValueOnce(FALL_WARNING)
      .mockResolvedValueOnce(reply({ reply: '119에 연결해 드릴게요.', handledBy: 'safety' }))
      .mockResolvedValueOnce(FALL_WARNING);
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '넘어져서 못 일어나겠어' });
    mockSendChoice.mockRejectedValueOnce(new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요'));
    await fireEvent.press(screen.getByRole('button', { name: '119에 전화해 주세요' }));
    await talk({ kind: 'text', text: '119 불러 줘' }); // 말로 대답 → 경고 닫힘
    await talk({ kind: 'text', text: '가슴이 너무 아파' }); // 새 경고
    mockSendChoice.mockResolvedValueOnce(CALLING_119);
    await fireEvent.press(screen.getByRole('button', { name: '119에 전화해 주세요' }));
    expect(mockSendChoice.mock.calls[1][2]).not.toBe(mockSendChoice.mock.calls[0][2]);
  });
});

describe('말로 등록 확인 카드 (T5)', () => {
  const dentist: TodoCard = {
    cardId: 'tc_1',
    stage: 'confirm',
    title: '치과 예약',
    date: '2026-11-29',
    datePhrase: '내일',
    timePhrase: '오후 3시 반',
    repeatPhrase: null,
    more: true,
  };
  const pill: TodoCard = {
    cardId: 'tc_2',
    stage: 'ask_time',
    title: '혈압약',
    date: null,
    datePhrase: null,
    timePhrase: null,
    repeatPhrase: '매일',
    more: false,
  };
  const confirmSaid = '내일 오후 3시 반 치과 예약, 등록해 드릴까요?';

  async function cardShown() {
    mockSendTurn.mockResolvedValue(reply({ reply: confirmSaid, handledBy: 'todos', todoCard: dentist }));
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '내일 오후 세 시 반에 치과 예약 있어요' });
  }

  it('A가 묻는 것과 같은 내용을 크게, 날짜는 읽은 그대로 + 실제 날짜', async () => {
    await cardShown();
    expect(screen.getByText('등록해 드릴까요?')).toBeTruthy();
    expect(screen.getByText('내일 (11월 29일 일요일)')).toBeTruthy();
    expect(screen.getByText('오후 3시 반')).toBeTruthy();
    expect(screen.getByText('치과 예약')).toBeTruthy();
    expect(screen.getByText('하나 더 있어요')).toBeTruthy();
    expect(screen.getByRole('button', { name: '네' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '아니요' })).toBeTruthy();
  });

  it('"네"는 그 카드에 대답하고, 끝난 카드는 결과 한 줄로 남고 다음 카드가 뜸', async () => {
    await cardShown();
    mockSendTodoAnswer.mockResolvedValue(
      reply({
        reply: '내일 오후 3시 반 치과 예약, 등록해 두었어요. 혈압약은 몇 시로 알려 드릴까요?',
        handledBy: 'todos',
        todoCard: pill,
        todoResult: {
          cardId: 'tc_1',
          result: 'registered',
          todoId: 't_1',
          nextAt: '2026-11-29T15:30:00+09:00',
          reminder: true,
          existingTodoId: null,
        },
      }),
    );
    await fireEvent.press(screen.getByRole('button', { name: '네' }));
    expect(mockSendTodoAnswer).toHaveBeenCalledWith('u_123', 'tc_1', 'yes', expect.stringMatching(/^m_/));
    expect(screen.getByText('✔ 등록해 두었어요')).toBeTruthy();
    expect(screen.getByText('오후 3시 반에 알려 드려요')).toBeTruthy();
    // 다음 카드: 시각을 묻는 버튼
    expect(screen.getByText('몇 시로 알려 드릴까요?')).toBeTruthy();
    expect(screen.getByText('매일')).toBeTruthy();
    for (const label of ['아침', '점심', '저녁', '주무시기 전', '몰라요']) {
      expect(screen.getByRole('button', { name: label })).toBeTruthy();
    }
    expect(screen.queryByRole('button', { name: '네' })).toBeNull(); // 지난 카드에는 버튼이 없음
    // 내일 할 일은 오늘 할 일에 없으므로 그 할 일을 바로 엶
    await fireEvent.press(screen.getByRole('button', { name: '할 일 보기' }));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/senior/todos/[id]', params: { id: 't_1' } });
  });

  it('CARD_GONE 뒤 다음 말에서 지난 결과와 현재 카드를 복구한다', async () => {
    await cardShown();
    mockSendTodoAnswer.mockRejectedValueOnce(new ApiError(0, 'NETWORK', 'offline')).mockResolvedValueOnce(null);
    await fireEvent.press(screen.getByRole('button', { name: '네' }));
    await fireEvent.press(screen.getByRole('button', { name: '아니요' }));
    expect(screen.queryByText('등록해 드릴까요?')).toBeNull();
    expect(screen.queryByText('네')).toBeNull();
    expect(screen.queryByText('아니요')).toBeNull();

    mockSendTurn.mockResolvedValue(reply({
      reply: '혈압약은 몇 시로 알려 드릴까요?',
      handledBy: 'todos',
      todoCard: pill,
      todoResult: {
        cardId: 'tc_1', result: 'registered', todoId: 't_1',
        nextAt: '2026-11-29T06:30:00Z', reminder: true, existingTodoId: null,
      },
    }));
    await talk({ kind: 'text', text: '지금 어떤 할 일이에요?' });
    expect(mockSendTurn).toHaveBeenLastCalledWith('u_123', '지금 어떤 할 일이에요?', expect.stringMatching(/^m_/), 'tc_1');
    expect(screen.getByText('✔ 등록해 두었어요')).toBeTruthy();
    expect(screen.getByText('오후 3시 반에 알려 드려요')).toBeTruthy();
    expect(screen.getByRole('button', { name: '아침' })).toBeTruthy();
  });

  it('응답을 못 받으면 같은 버튼을 다시 누를 때 같은 message_id로', async () => {
    await cardShown();
    mockSendTodoAnswer.mockRejectedValueOnce(new ApiError(0, 'NETWORK', 'offline'));
    await fireEvent.press(screen.getByRole('button', { name: '네' }));
    expect(screen.getByText(CHOICE_FAILED)).toBeTruthy();
    mockSendTodoAnswer.mockResolvedValue(reply({ reply: '등록해 두었어요.', handledBy: 'todos' }));
    await fireEvent.press(screen.getByRole('button', { name: '네' }));
    const [first, second] = mockSendTodoAnswer.mock.calls;
    expect(second[3]).toBe(first[3]);
  });

  it('말로 대답해도 카드가 바뀌고, 거절한 카드는 "등록하지 않음"', async () => {
    await cardShown();
    mockSendTurn.mockResolvedValue(
      reply({
        reply: '알겠어요, 등록하지 않을게요.',
        handledBy: 'todos',
        todoResult: {
          cardId: 'tc_1',
          result: 'declined',
          todoId: null,
          nextAt: null,
          reminder: false,
          existingTodoId: null,
        },
      }),
    );
    await talk({ kind: 'text', text: '아니 됐어요' });
    // 말에도 보고 있던 카드를 실어 보냄 (A가 지난 카드에 대한 말을 다음 카드의 대답으로 읽지 않게)
    expect(mockSendTurn).toHaveBeenLastCalledWith('u_123', '아니 됐어요', expect.stringMatching(/^m_/), 'tc_1');
    expect(screen.getByText('등록하지 않음')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '네' })).toBeNull();
    expect(mockSendTodoAnswer).not.toHaveBeenCalled();
  });

  it('경고 중에는 카드 버튼을 막음', async () => {
    mockSendTurn.mockResolvedValue(
      reply({
        reply: '잠깐만요.',
        handledBy: 'safety',
        warning: { type: 'fraud', choices: ['guardian_check_requested', 'dismissed'] },
        todoCard: dentist,
      }),
    );
    await render(<SeniorTalk />);
    await talk({ kind: 'text', text: '…' });
    await fireEvent.press(screen.getByRole('button', { name: '네' }));
    expect(mockSendTodoAnswer).not.toHaveBeenCalled();
  });
});
