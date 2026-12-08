import { Api } from '@/api/config';
import { sendJson } from '@/api/http';

/**
 * A 대화 API (`server/companion/api_server.py`, #21). 어르신 말 한 마디(글자) → AI 답 한 마디.
 * 소리는 앱이 다룹니다 (기기 STT·TTS). A는 글자만 받습니다.
 */

/** A가 앱에 걸어 달라는 전화. 어르신이 경고 뒤에 고른 것 (safety/flow.py CALL_ACTIONS) */
export type CallAction = 'call_119' | 'call_guardian' | 'call_109';

export type TurnReply = {
  reply: string;
  /** safety(사기·응급 경고) / usage(오늘 대화 마무리) / todos(할 일 확인) / chat(말벗) */
  handledBy: string;
  conversationId: string;
  action: CallAction | null;
};

const ACTIONS: readonly string[] = ['call_119', 'call_guardian', 'call_109'];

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
  const data = await sendJson<{ reply: string; handled_by: string; conversation_id: string; action: string | null }>(
    'POST',
    `${Api.companion}/conversation/turns`,
    { user_id: userId, text, message_id: messageId },
    TURN_TIMEOUT_MS,
  );
  return {
    reply: data.reply,
    handledBy: data.handled_by,
    conversationId: data.conversation_id,
    action: data.action && ACTIONS.includes(data.action) ? (data.action as CallAction) : null,
  };
}
