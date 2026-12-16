import { Api } from '@/api/config';
import { ApiError, getJson, sendJson } from '@/api/http';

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

/** 할 일 확인 카드 버튼 (A `todos/flow.py` BUTTON_SAID). confirm은 yes·no, ask_time은 나머지 */
export type TodoAnswer = 'yes' | 'no' | 'morning' | 'noon' | 'evening' | 'bedtime' | 'unknown';

/**
 * 대답을 기다리는 할 일 확인 카드 (T5, `docs/screens/senior-todos.md`). 글은 A가 소리로 한 말과 같은 내용.
 * 내용이 바뀌면(시각을 바로잡음, 다음 단계) A가 새 cardId를 줌
 */
export type TodoCard = {
  cardId: string;
  stage: 'confirm' | 'ask_time';
  title: string;
  /** 실제 날짜 (반복이면 null) */
  date: string | null;
  /** A가 소리로 읽은 날짜: "내일", "12월 3일 목요일" */
  datePhrase: string | null;
  /** "오후 3시 반" / "아침". 모르면 null */
  timePhrase: string | null;
  /** "매일" / "매주 월·목요일" */
  repeatPhrase: string | null;
  /** 이 카드 뒤에 물어볼 할 일이 더 있음 */
  more: boolean;
};

/** 이번 답에서 끝난 카드와 결과 */
export type TodoResult = {
  cardId: string;
  result: 'registered' | 'already' | 'declined' | 'not_registered' | 'failed';
  todoId: string | null;
  nextAt: string | null;
  reminder: boolean;
  existingTodoId: string | null;
};

export type TurnReply = {
  reply: string;
  /** safety(사기·응급 경고) / usage(오늘 대화 마무리) / todos(할 일 확인) / chat(말벗) */
  handledBy: string;
  conversationId: string;
  action: CallAction | null;
  warning: Warning | null;
  todoCard: TodoCard | null;
  /**
   * A가 대답을 기다리는 카드의 card_id. 앱이 모르는 단계라 카드를 그리지 않아도(todoCard null) 있음 →
   * 다음 말에 실어 보내서 말로는 대답할 수 있게 (없으면 A가 그 카드를 못 보신 것으로 보고 같은 질문을 되풀이)
   */
  todoCardId?: string | null;
  todoResult: TodoResult | null;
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
  todo_card?: RawTodoCard | null;
  todo_result?: RawTodoResult | null;
};

type RawTodoCard = {
  card_id: string;
  stage: string;
  title: string;
  date: string | null;
  date_phrase: string | null;
  time_phrase: string | null;
  repeat_phrase: string | null;
  more: boolean;
};

type RawTodoResult = {
  card_id: string;
  result: string;
  todo_id?: string | null;
  next_at?: string | null;
  reminder?: boolean | null;
  existing_todo_id?: string | null;
};

const RESULTS: readonly string[] = ['registered', 'already', 'declined', 'not_registered', 'failed'];

/** 모르는 단계면 카드를 띄우지 않음 (말로는 대답할 수 있음: card_id는 todoCardId로 따로 둠) */
function toTodoCard(raw: RawTodoCard | null | undefined): TodoCard | null {
  if (!raw || (raw.stage !== 'confirm' && raw.stage !== 'ask_time')) return null;
  return {
    cardId: raw.card_id,
    stage: raw.stage,
    title: raw.title,
    date: raw.date ?? null,
    datePhrase: raw.date_phrase ?? null,
    timePhrase: raw.time_phrase ?? null,
    repeatPhrase: raw.repeat_phrase ?? null,
    more: raw.more === true,
  };
}

function toTodoResult(raw: RawTodoResult | null | undefined): TodoResult | null {
  if (!raw || !RESULTS.includes(raw.result)) return null;
  return {
    cardId: raw.card_id,
    result: raw.result as TodoResult['result'],
    todoId: raw.todo_id ?? null,
    nextAt: raw.next_at ?? null,
    reminder: raw.reminder === true,
    existingTodoId: raw.existing_todo_id ?? null,
  };
}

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
    todoCard: toTodoCard(data.todo_card),
    todoCardId: typeof data.todo_card?.card_id === 'string' ? data.todo_card.card_id : null,
    todoResult: toTodoResult(data.todo_result),
  };
}

/**
 * A는 Claude·B를 차례로 불러서 한 마디에 몇 초 걸립니다 (voice-stack.md 6장: LLM만 1.6~3.4초, B 호출 최대 약 7초).
 * 다른 화면의 8초로는 응급 경고 중에 끊길 수 있어서 길게
 */
const TURN_TIMEOUT_MS = 20_000;

/**
 * 한 마디 보내기. messageId는 말 한 마디마다 새로 만들고, 답을 못 받아 다시 보낼 때만 같은 값을 씁니다
 * (A가 처리하지 않고 같은 답을 돌려줌. 응급 알림이 두 번 가지 않게). 실패하면 ApiError.
 * cardId: 이 말을 들을 때 보여 드리던 할 일 확인 카드 (없으면 null). A의 카드와 다르면 A가 이 말을 카드의 대답으로
 * 읽지 않고 지금 카드를 다시 여쭘 (버튼 응답을 못 받아 앞 카드가 남은 채 "네"라고 하셔도 다음 할 일이 등록되지 않게)
 */
export async function sendTurn(
  userId: string,
  text: string,
  messageId: string,
  cardId: string | null,
): Promise<TurnReply> {
  const data = await sendJson<RawReply>(
    'POST',
    `${Api.companion}/conversation/turns`,
    { user_id: userId, text, message_id: messageId, card_id: cardId },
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

/**
 * 할 일 확인 카드 버튼 (`POST /conversation/todo-answer`). 말로 "네"·"아침"이라고 한 것과 같이 A가 처리함.
 * 지금 카드가 아니면(이미 말로 대답했거나 다음 카드로 넘어감, 409 CARD_GONE) null — A는 아무것도 하지 않음.
 * 그 밖의 실패는 ApiError. 응답을 못 받아 다시 누르면 같은 messageId로 (A가 두 번 처리하지 않음)
 */
export async function sendTodoAnswer(
  userId: string,
  cardId: string,
  answer: TodoAnswer,
  messageId: string,
): Promise<TurnReply | null> {
  try {
    const data = await sendJson<RawReply>(
      'POST',
      `${Api.companion}/conversation/todo-answer`,
      { user_id: userId, card_id: cardId, answer, message_id: messageId },
      TURN_TIMEOUT_MS,
    );
    return toReply(data);
  } catch (e) {
    if (e instanceof ApiError && e.status === 409 && e.code === 'CARD_GONE') return null;
    throw e;
  }
}

/** 추천에 붙은 근처 모임 (명세 5를 A가 그대로 넘김). 시각·장소·자리는 B가 준 그대로 */
export type Meetup = {
  meetupId: string;
  title: string;
  hobby: string;
  placeName: string;
  regionName: string;
  startsAt: string;
  capacity: number;
  joinedCount: number;
};

/** 오늘의 추천 하나 (A `GET /recommendations`, recommend/engine.py Recommendation) */
export type Recommendation = {
  activity: string;
  /** health / mood / hobby / weather / daily / interest(저장된 관심사에 맞는 모임) */
  kind: string;
  /** 활동을 권하는 말 */
  say: string;
  meetup: Meetup | null;
  /** 모임 안내 문장 ("12월 6일 일요일 오전 10시에 … 모임이 있대요. 자리가 4개 남았어요.") */
  meetupSay: string | null;
  /** 돈 이야기 안내 (모임을 처음 추천할 때 한 번) */
  notice: string | null;
  /** 소리로 읽을 전체 문장 (say + meetupSay + notice) */
  speech: string;
};

type RawMeetup = {
  meetup_id: string;
  title: string;
  hobby: string;
  place_name: string;
  region_name: string;
  starts_at: string;
  capacity: number;
  joined_count: number;
};

type RawRecommendation = {
  activity: string;
  kind: string;
  say: string;
  meetup: RawMeetup | null;
  meetup_say: string | null;
  notice: string | null;
  speech: string;
};

/**
 * A는 처음 부를 때 Claude로 활동을 만들고(몇 초) 모임은 B에 매번 물어서, 한 마디(20초)만큼 기다림.
 * 그 뒤에는 어르신이 새로 말씀하시기 전까지 같은 활동을 바로 돌려줌
 */
const RECOMMEND_TIMEOUT_MS = 20_000;

/** 오늘의 추천 2~3개 (#34). B에 사용자가 없거나 추천할 것이 없으면 빈 목록. 실패는 ApiError */
export async function fetchRecommendations(userId: string): Promise<Recommendation[]> {
  const data = await getJson<{ recommendations: RawRecommendation[] }>(
    `${Api.companion}/recommendations?user_id=${encodeURIComponent(userId)}`,
    RECOMMEND_TIMEOUT_MS,
  );
  return data.recommendations.map((r) => ({
    activity: r.activity,
    kind: r.kind,
    say: r.say,
    meetup: r.meetup
      ? {
          meetupId: r.meetup.meetup_id,
          title: r.meetup.title,
          hobby: r.meetup.hobby,
          placeName: r.meetup.place_name,
          regionName: r.meetup.region_name,
          startsAt: r.meetup.starts_at,
          capacity: r.meetup.capacity,
          joinedCount: r.meetup.joined_count,
        }
      : null,
    meetupSay: r.meetup_say ?? null,
    notice: r.notice ?? null,
    speech: r.speech,
  }));
}
