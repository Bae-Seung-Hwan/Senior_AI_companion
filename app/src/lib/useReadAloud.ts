import { useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';

import { SPEECH_RATE } from '@/lib/talk';
import { speak, stopSpeaking } from '@/voice/speaker';

/**
 * 🔊 읽어 주기 버튼 (화면마다 하나, 구성안 "음성 우선"). 읽는 중에 다시 누르면 멈춤. 화면을 떠나면 멈춤.
 * 늦게 끝난 앞 읽기가 "읽는 중" 표시를 끄지 않게 마지막으로 시작한 읽기만 반영합니다.
 */
export function useReadAloud(): { reading: boolean; toggle: (text: string) => void } {
  const [reading, setReading] = useState(false);
  const latest = useRef(0);

  const stop = useCallback(() => {
    latest.current++;
    stopSpeaking();
    setReading(false);
  }, []);

  const toggle = useCallback(
    (text: string) => {
      if (reading) {
        stop();
        return;
      }
      const id = ++latest.current;
      setReading(true);
      void speak(text, SPEECH_RATE).then(() => {
        if (id === latest.current) setReading(false);
      });
    },
    [reading, stop],
  );

  useFocusEffect(useCallback(() => stop, [stop]));
  return { reading, toggle };
}
