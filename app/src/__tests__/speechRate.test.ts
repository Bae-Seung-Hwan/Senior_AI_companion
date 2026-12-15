import { SPEECH_RATE, speechRate } from '@/lib/talk';

it('speechRate: 기본 0.85에 tts_speed를 곱함', () => {
  expect(speechRate(1.0)).toBeCloseTo(0.85);
  expect(speechRate(0.9)).toBeCloseTo(0.765);
  expect(speechRate(2)).toBeCloseTo(1.7);
  expect(SPEECH_RATE).toBeCloseTo(0.85);
});

it.each([undefined, null, '1.2', NaN, 0, 0.49, 2.01, Infinity])('speechRate(%p): 이상한 값이면 0.85', (v) => {
  expect(speechRate(v)).toBe(0.85);
});
