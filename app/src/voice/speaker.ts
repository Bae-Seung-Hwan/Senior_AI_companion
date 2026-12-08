import * as Speech from 'expo-speech';

/**
 * 기기 음성 합성 (TTS, #20). `expo-speech` (기술 스택 6장).
 * 화면은 이 파일만 보고 네이티브 모듈은 직접 부르지 않습니다 (테스트에서 이 파일을 통째로 바꿈).
 */

/** 다 읽었거나, 멈췄거나, 실패하면 풀림 (거부되지 않음. 소리가 안 나와도 글자는 화면에 있음) */
export function speak(text: string, rate: number): Promise<void> {
  return new Promise((resolve) => {
    try {
      Speech.speak(text, {
        language: 'ko-KR',
        rate,
        onDone: () => resolve(),
        onStopped: () => resolve(),
        onError: () => resolve(),
      });
    } catch {
      resolve();
    }
  });
}

export function stopSpeaking(): void {
  Speech.stop().catch(() => {});
}
