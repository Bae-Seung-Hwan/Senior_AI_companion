import { listen } from '@/voice/recognizer';

// 네이티브 모듈 대신: 등록한 듣는 함수를 테스트가 직접 부름
type Handler = (e: unknown) => void;
const mockHandlers: Record<string, Handler[]> = {};
const mockModule = {
  available: true,
  granted: true,
  start: jest.fn(),
  stop: jest.fn(),
  abort: jest.fn(),
};
jest.mock('expo-speech-recognition', () => ({
  ExpoSpeechRecognitionModule: {
    addListener: (name: string, fn: Handler) => {
      (mockHandlers[name] ??= []).push(fn);
      return { remove: () => (mockHandlers[name] = mockHandlers[name].filter((f) => f !== fn)) };
    },
    isRecognitionAvailable: () => mockModule.available,
    requestPermissionsAsync: async () => ({ granted: mockModule.granted }),
    start: (o: unknown) => mockModule.start(o),
    stop: () => mockModule.stop(),
    abort: () => mockModule.abort(),
  },
}));

function emit(name: string, e: unknown = null) {
  (mockHandlers[name] ?? []).forEach((f) => f(e));
}
const result = (transcript: string, isFinal: boolean) => ({ isFinal, results: [{ transcript }] });
const started = () => new Promise((r) => setTimeout(r, 0)); // 권한 확인(비동기) 뒤 start

beforeEach(() => {
  for (const k of Object.keys(mockHandlers)) delete mockHandlers[k];
  mockModule.available = true;
  mockModule.granted = true;
  jest.clearAllMocks();
});

it('한국어로 듣고, 중간 글자를 알려 주고, 마지막 글자를 돌려줌', async () => {
  const partials: string[] = [];
  const l = listen({ onPartial: (t) => partials.push(t) });
  await started();
  expect(mockModule.start).toHaveBeenCalledWith(expect.objectContaining({ lang: 'ko-KR', interimResults: true }));
  emit('result', result('오늘 손주가', false));
  emit('result', result(' 오늘 손주가 다녀갔어요 ', true));
  await expect(l.result).resolves.toEqual({ kind: 'text', text: '오늘 손주가 다녀갔어요' });
  expect(partials).toEqual(['오늘 손주가']);
  expect(Object.values(mockHandlers).flat()).toHaveLength(0); // 끝나면 듣는 함수를 모두 뗌
});

it('말하다 멈췄는데 no-speech가 와도 들은 데까지 보냄', async () => {
  const l = listen();
  await started();
  emit('result', result('혈압약 먹었', false));
  emit('error', { error: 'no-speech', message: '' });
  await expect(l.result).resolves.toEqual({ kind: 'text', text: '혈압약 먹었' });
});

it.each([
  ['no-speech', 'silence'],
  ['speech-timeout', 'silence'],
  ['not-allowed', 'denied'],
  ['language-not-supported', 'unavailable'],
  ['network', 'failed'],
])('오류 %s → %s', async (code, kind) => {
  const l = listen();
  await started();
  emit('error', { error: code, message: '' });
  await expect(l.result).resolves.toEqual({ kind });
});

it('아무것도 못 듣고 끝나면 silence', async () => {
  const l = listen();
  await started();
  emit('end');
  await expect(l.result).resolves.toEqual({ kind: 'silence' });
});

it('권한을 안 주시면 시작하지 않고 denied', async () => {
  mockModule.granted = false;
  const l = listen();
  await expect(l.result).resolves.toEqual({ kind: 'denied' });
  expect(mockModule.start).not.toHaveBeenCalled();
});

it('음성 인식이 없는 기기는 unavailable', async () => {
  mockModule.available = false;
  await expect(listen().result).resolves.toEqual({ kind: 'unavailable' });
});

it('cancel은 cancelled로 끝내고 기기 듣기를 버림. 권한 창이 늦게 닫혀도 시작하지 않음', async () => {
  const l = listen();
  l.cancel();
  await expect(l.result).resolves.toEqual({ kind: 'cancelled' });
  expect(mockModule.abort).toHaveBeenCalled();
  await started();
  expect(mockModule.start).not.toHaveBeenCalled();
});
