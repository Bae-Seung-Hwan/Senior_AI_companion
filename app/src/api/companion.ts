import { Api } from '@/api/config';
import { ApiError, sendJson } from '@/api/http';

/**
 * A 대화 API (`server/companion/api_server.py`, #21). 어르신 말 한 마디(글자) → AI 답 한 마디.
 * 소리는 앱이 다룹니다 (기기 STT·TTS). A는 글자만 받습니다.
 */

/** A가 앱에 걸어 달라는 전화. 어르신이 경고 뒤에 고른 것 (safety/flow.py CALL_ACTIONS) */
export type CallAction = 'call_119' | 'call_guardian' | 'call_109';

/** 경고 화면(#27) 버튼. 명세 4 user_response 값 (safety/flow.py BUTTON_CHOICES) */
export type SafetyChoice =
  | 'guardian_check_requested'
  | 'guardian_call_requested'
  | 'call_119_requested'
  | 'helpline_109'
  | 'dismissed';

/** A가 대답을 기다리는 사기·응급 경고. 있는 동안 경고 화면을 띄움 */
export type Warning = { type: 'fraud' | 'emergency'; choices: SafetyChoice[] };

export type TurnReply = {
  reply: string;
  /** safety(사기·응급 경고) / usage(오늘 대화 마무리) / todos(할 일 확인) / chat(말벗) */
  handledBy: string;
  conversationId: string;
  action: CallAction | null;
  warning: Warning | null;
};

const ACTIONS: readonly string[] = ['call_119', 'call_guardian', 'call_109'];
/** safety-choice 409: 앱의 경고 화면이 A의 지금 경고와 다름 → 화면을 닫음 */
const WARNING_GONE: readonly string[] = ['NO_WARNING', 'CHOICE_NOT_OFFERED'];
const CHOICES: readonly string[] = [
  'guardian_check_requested',
  'guardian_call_requested',
  'call_119_requested',
  'helpline_109',
  'dismissed',
];

type RawReply = {
  reply: string;
  handled_by: string;
  conversation_id: string;
  action: string | null;
  warning?: { type?: string; choices?: unknown } | null;
};

/** 모르는 값은 버림. 버튼이 하나도 안 남으면 경고 화면을 띄우지 않음 (말로는 대답할 수 있음) */
function toWarning(raw: RawReply['warning']): Warning | null {
  if (!raw || (raw.type !== 'fraud' && raw.type !== 'emergency') || !Array.isArray(raw.choices)) return null;
  const choices = raw.choices.filter((c): c is SafetyChoice => typeof c === 'string' && CHOICES.includes(c));
  return choices.length > 0 ? { type: raw.type, choices } : null;
}

function toReply(data: RawReply): TurnReply {
  return {
    reply: data.reply,
    handledBy: data.handled_by,
    conversationId: data.conversation_id,
    action: data.action && ACTIONS.includes(data.action) ? (data.action as CallAction) : null,
    warning: toWarning(data.warning),
  };
}

/**
 * A는 Claude·B를 차례로 불러서 한 마디에 몇 초 걸립니다 (voice-stack.md 6장: LLM만 1.6~3.4초, B 호출 최대 약 7초).
 * 다른 화면의 8초로는 응급 경고 중에 끊길 수 있어서 길게
 */
const TURN_TIMEOUT_MS = 20_000;

/**
 * 한 마디 보내기. messageId는 말 한 마디마다 새로 만들고, 답을 못 받아 다시 보낼 때만 같은 값을 씁니다
 * (A가 처리하지 않고 같은 답을 돌려줌. 응급 알림이 두 번 가지 않게). 실패하면 ApiError
 */
export async function sendTurn(userId: string, text: string, messageId: string): Promise<TurnReply> {
  const data = await sendJson<RawReply>(
    'POST',
    `${Api.companion}/conversation/turns`,
    { user_id: userId, text, message_id: messageId },
    TURN_TIMEOUT_MS,
  );
  return toReply(data);
}

/**
 * 경고 화면 버튼 (`POST /conversation/safety-choice`). 말로 고른 것과 같이 A가 B에 4-2를 보냄.
 * 기다리는 경고가 없거나(이미 말로 고르셨거나 대화가 끝남, 409 NO_WARNING) 지금 경고에 없는 버튼이면
 * (화면이 지난 경고, 409 CHOICE_NOT_OFFERED) null. 그 밖의 실패는 ApiError.
 * 응답을 못 받아 다시 누르면 같은 messageId로 보냄 (A가 두 번 보내지 않고, 앞서 정한 action을 돌려줌)
 */
export async function sendChoice(userId: string, choice: SafetyChoice, messageId: string): Promise<TurnReply | null> {
  try {
    const data = await sendJson<RawReply>(
      'POST',
      `${Api.companion}/conversation/safety-choice`,
      { user_id: userId, choice, message_id: messageId },
      TURN_TIMEOUT_MS,
    );
    return toReply(data);
  } catch (e) {
    if (e instanceof ApiError && e.status === 409 && WARNING_GONE.includes(e.code)) return null;
    throw e;
  }
}
