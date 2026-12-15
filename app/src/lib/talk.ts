import type { CallAction, SafetyChoice, Warning } from '@/api/companion';

/**
 * 대화 화면(#19)에서 앱이 직접 하는 말. A가 답하지 못할 때만 씁니다 (평소 말은 모두 A의 `reply`).
 * 화면에 보이는 글자와 소리로 읽는 말이 같습니다.
 */

/** 조용했거나 못 알아들음 (#20 "실패·무음 처리") */
export const DIDNT_HEAR = '잘 못 들었어요. 다시 말씀해 주세요.';
/** 녹음 오류·네트워크 등 */
export const LISTEN_FAILED = '지금은 말씀을 듣지 못했어요. 말하기를 다시 눌러 주세요.';
export const MIC_DENIED = '마이크를 쓸 수 없어요. 휴대폰 설정에서 이 앱의 마이크와 음성 인식을 켜 주세요.';
export const NO_RECOGNIZER = '이 휴대폰에서는 말로 이야기하기를 쓸 수 없어요.';
/** A에 못 보냄. 같은 message_id로 다시 보내면 A가 두 번 처리하지 않음 */
export const SEND_FAILED = '지금은 대답을 드리지 못했어요. 다시 보내기를 눌러 주세요.';
/** A가 400 (너무 긴 말 등). 같은 말을 다시 보내도 같아서 다시 말씀해 달라고 */
export const NOT_UNDERSTOOD = '제가 잘 못 알아들었어요. 다시 말씀해 주세요.';
export const GUARDIAN_NO_NUMBER = '보호자분 번호를 아직 몰라요. 휴대폰 연락처에서 전화해 주세요.';

/** 기기 보통 속도(1.0)보다 조금 천천히 (#20 "느린 속도 기본값") */
const BASE_RATE = 0.85;

/**
 * 말하기 속도 = 기본 0.85 × 어르신 설정 `preferences.tts_speed`(명세 7, 기본 1.0).
 * 값이 없거나 숫자가 아니거나 0.5~2.0 밖이면 설정을 무시하고 0.85.
 */
export function speechRate(ttsSpeed?: unknown): number {
  const ok = typeof ttsSpeed === 'number' && ttsSpeed >= 0.5 && ttsSpeed <= 2;
  return ok ? BASE_RATE * ttsSpeed : BASE_RATE;
}

// shortcut: 앱이 명세 7을 받을 경로가 아직 없어 기본값(tts_speed 1.0) 고정. 경로가 생기면 speechRate(user.preferences.tts_speed)로 바꿈
export const SPEECH_RATE = speechRate();

/** 경고 화면(#27) 맨 위 큰 글씨 */
export const WARNING_TITLE: Record<Warning['type'], string> = {
  fraud: '잠깐만요, 확인이 필요해요',
  emergency: '도움이 필요하세요?',
};

/** 경고 화면 버튼 글자. 대화에도 어르신이 고른 말로 남김 */
export const CHOICE_LABEL: Record<SafetyChoice, string> = {
  guardian_check_requested: '가족에게 확인해 볼게요',
  guardian_call_requested: '보호자분께 전화해 주세요',
  call_119_requested: '119에 전화해 주세요',
  helpline_109: '109 상담 전화 연결',
  dismissed: '괜찮아요',
};

/** 전화를 거는 버튼 → 걸 전화. A에 못 보내도 이 전화는 바로 엶 (급할 때 서버를 기다리지 않게) */
export const CHOICE_CALL: Partial<Record<SafetyChoice, CallAction>> = {
  call_119_requested: 'call_119',
  helpline_109: 'call_109',
  guardian_call_requested: 'call_guardian',
};

/** 버튼 선택을 A에 못 보냄 (전화를 거는 버튼은 전화 앱을 먼저 엶) */
export const CHOICE_FAILED = '지금은 전해 드리지 못했어요. 버튼을 다시 눌러 주세요.';
/** A가 버튼 선택을 받지 않음 (4xx). 다시 눌러도 같아서 말로 대답해 달라고 */
export const CHOICE_REJECTED = '버튼으로는 전해 드리지 못했어요. 말로 대답해 주세요.';

/** 전화 버튼 글자 */
export const CALL_LABEL: Record<CallAction, string> = {
  call_119: '119에 전화하기',
  call_109: '109에 전화하기',
  call_guardian: '보호자분께 전화하기',
};

/**
 * 걸 번호. 보호자 번호는 아직 어르신 앱이 받을 곳이 없어서 null (명세 7 `guardians`에 번호 없음).
 * null이면 전화 앱을 열지 않고 GUARDIAN_NO_NUMBER를 보여 드립니다
 */
export function callNumber(action: CallAction): string | null {
  if (action === 'call_119') return '119';
  if (action === 'call_109') return '109';
  return null;
}

/** A `message_id` 규칙: 영문·숫자·_·- 64자까지 (api_server.py) */
export function newMessageId(): string {
  const c = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto;
  if (c?.randomUUID) return `m_${c.randomUUID()}`;
  return `m_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 12)}`;
}
