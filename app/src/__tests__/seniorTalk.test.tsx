import { act, fireEvent, render, renderHook, screen } from '@testing-library/react-native';
import { AccessibilityInfo } from 'react-native';

import type { TurnReply } from '@/api/companion';
import { ApiError } from '@/api/http';
import SeniorTalk from '@/app/senior/talk';
import {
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
  return { SafeAreaView: View };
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

const mockSendTurn = jest.fn<Promise<TurnReply>, [string, string, string]>();
jest.mock('@/api/companion', () => ({
  sendTurn: (userId: string, text: string, messageId: string) => mockSendTurn(userId, text, messageId),
}));

const mockOpenDialer = jest.fn((_n: string | null) => Promise.resolve(null));
jest.mock('@/lib/call', () => ({ openDialer: (n: string | null) => mockOpenDialer(n) }));

function reply(over: Partial<TurnReply> = {}): TurnReply {
  return { reply: '손주가 와서 좋으셨겠어요.', handledBy: 'chat', conversationId: 'c_1', action: null, ...over };
}

beforeEach(() => {
  mockListens = [];
  mockSpeak.mockClear();
  mockStopSpeaking.mockClear();
  mockSendTurn.mockReset();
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

  expect(mockSendTurn).toHaveBeenCalledWith('u_123', '오늘 손주가 다녀갔어요', expect.stringMatching(/^m_/));
  expect(screen.getByText('오늘 손주가 다녀갔어요')).toBeTruthy();
  expect(screen.getByText('손주가 와서 좋으셨겠어요.')).toBeTruthy();
  expect(mockSpeak).toHaveBeenCalledWith('손주가 와서 좋으셨겠어요.', SPEECH_RATE);
  expect(SPEECH_RATE).toBeLessThan(1); // 느린 속도 기본값 (#20)
  expect(screen.getByText('말하기를 누르고 말씀해 주세요')).toBeTruthy();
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
