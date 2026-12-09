import { ExpoSpeechRecognitionModule } from 'expo-speech-recognition';

/**
 * 기기 음성 인식 (STT, #20). iOS `SFSpeechRecognizer`·Android `SpeechRecognizer`를 `expo-speech-recognition`으로 씁니다
 * (기술 스택 6장 "STT·TTS: 기기 내장"). 소리는 앱 밖으로 보내지 않고 글자만 A에 보냅니다.
 * 단, 기기 인식기 자체가 소리를 제조사 서버(Google·Apple)로 보낼 수 있습니다 (`requiresOnDeviceRecognition`을 켜면 한국어
 * 모델이 없는 기기에서 아예 안 돼서 끔). 어르신 녹음 비교(voice-stack.md 5장) 뒤 바꿀지 정합니다.
 *
 * 화면은 이 파일만 보고 네이티브 모듈은 직접 부르지 않습니다 (테스트에서 이 파일을 통째로 바꿈).
 */

/** 한 번 듣기의 결과 */
export type Heard =
  | { kind: 'text'; text: string }
  /** 아무 말도 못 알아들음 (조용했거나 너무 짧음) → "다시 말씀해 주세요" */
  | { kind: 'silence' }
  /** 마이크·음성 인식 권한이 없음 → 설정에서 켜 달라고 안내 */
  | { kind: 'denied' }
  /** 이 기기에서 음성 인식을 못 씀 (인식 서비스 없음, 한국어 미지원, 다른 앱이 쓰는 중) */
  | { kind: 'unavailable' }
  /** 그 밖의 실패 (네트워크, 녹음 오류, 전화가 옴) → 다시 눌러 달라고 안내 */
  | { kind: 'failed' }
  /** 화면을 떠나는 등 앱이 그만둠 → 아무 말도 하지 않음 */
  | { kind: 'cancelled' };

export type Listening = {
  /** 듣기가 끝나면 한 번 풀림 (거부되지 않음) */
  result: Promise<Heard>;
  /** "다 말했어요": 지금까지 들은 것으로 끝냄 */
  stop: () => void;
  /** 버림 (결과는 cancelled) */
  cancel: () => void;
};

export type ListenOptions = {
  /** 말하는 중에 지금까지 알아들은 글자 (화면에 바로 보여 드림) */
  onPartial?: (text: string) => void;
};

/** 어르신이 말을 잠깐 멈춰도 끝내지 않게 (Android 기본은 1초 남짓이라 문장 중간에 끊김) */
const SILENCE_MS = 2500;

function heardFromError(code: string): Heard {
  switch (code) {
    case 'no-speech':
    case 'speech-timeout':
      return { kind: 'silence' };
    case 'not-allowed':
      return { kind: 'denied' };
    case 'service-not-allowed':
    case 'language-not-supported':
    case 'busy':
      return { kind: 'unavailable' };
    case 'aborted':
      return { kind: 'cancelled' };
    default:
      return { kind: 'failed' };
  }
}

/** 권한을 묻고(처음 한 번 시스템 창) 한 번 듣습니다. 끝나면 `result`가 풀립니다 */
export function listen({ onPartial }: ListenOptions = {}): Listening {
  let finished = false;
  let latest = '';
  let resolve: (h: Heard) => void = () => {};
  const result = new Promise<Heard>((r) => {
    resolve = r;
  });
  const subs: { remove: () => void }[] = [];
  const finish = (h: Heard) => {
    if (finished) return;
    finished = true;
    subs.forEach((s) => s.remove());
    resolve(h);
  };

  subs.push(
    ExpoSpeechRecognitionModule.addListener('result', (e) => {
      const text = (e.results[0]?.transcript ?? '').trim();
      if (text) latest = text;
      if (e.isFinal) finish(latest ? { kind: 'text', text: latest } : { kind: 'silence' });
      else if (text) onPartial?.(text);
    }),
    ExpoSpeechRecognitionModule.addListener('nomatch', () => finish({ kind: 'silence' })),
    ExpoSpeechRecognitionModule.addListener('error', (e) => {
      // 말하다 멈췄는데 오류가 와도 들은 것이 있으면 그걸로 (Android는 끝에 no-speech를 주기도 함)
      const h = heardFromError(e.error);
      finish(latest && h.kind !== 'cancelled' && h.kind !== 'denied' ? { kind: 'text', text: latest } : h);
    }),
    ExpoSpeechRecognitionModule.addListener('end', () =>
      finish(latest ? { kind: 'text', text: latest } : { kind: 'silence' }),
    ),
  );

  void (async () => {
    try {
      if (!ExpoSpeechRecognitionModule.isRecognitionAvailable()) return finish({ kind: 'unavailable' });
      const permission = await ExpoSpeechRecognitionModule.requestPermissionsAsync();
      if (finished) return;
      if (!permission.granted) return finish({ kind: 'denied' });
      ExpoSpeechRecognitionModule.start({
        lang: 'ko-KR',
        interimResults: true,
        continuous: false,
        maxAlternatives: 1,
        androidIntentOptions: { EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS: SILENCE_MS },
      });
    } catch {
      finish({ kind: 'failed' });
    }
  })();

  return {
    result,
    stop: () => {
      if (!finished) ExpoSpeechRecognitionModule.stop();
    },
    cancel: () => {
      if (finished) return;
      finish({ kind: 'cancelled' });
      ExpoSpeechRecognitionModule.abort();
    },
  };
}
