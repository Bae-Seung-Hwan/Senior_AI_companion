import { sendChoice, sendTodoAnswer, sendTurn } from '@/api/companion';
import { Api } from '@/api/config';
import { callNumber, newMessageId } from '@/lib/talk';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function respond(body: unknown) {
  const fetch = jest.fn().mockResolvedValue({ ok: true, status: 200, json: async () => body });
  globalThis.fetch = fetch;
  return fetch;
}

it('A에 말 한 마디를 보내고 답을 앱 모양으로', async () => {
  const fetch = respond({ reply: '좋으셨겠어요.', handled_by: 'chat', conversation_id: 'c_1', action: null });
  await expect(sendTurn('u_123', '손주가 왔어요', 'm_1', 'tc_1')).resolves.toEqual({
    reply: '좋으셨겠어요.',
    handledBy: 'chat',
    conversationId: 'c_1',
    action: null,
    warning: null,
    todoCard: null,
    todoCardId: null,
    todoResult: null,
  });
  const [url, init] = fetch.mock.calls[0];
  expect(url).toBe(`${Api.companion}/conversation/turns`);
  expect(init.method).toBe('POST');
  expect(JSON.parse(init.body)).toEqual({ user_id: 'u_123', text: '손주가 왔어요', message_id: 'm_1', card_id: 'tc_1' });
});

it('아는 전화 요청만 action으로 (모르는 값은 null: 엉뚱한 번호를 열지 않게)', async () => {
  respond({ reply: '119에 연결해 드릴게요.', handled_by: 'safety', conversation_id: 'c_1', action: 'call_119' });
  await expect(sendTurn('u_123', '119', 'm_2', null)).resolves.toMatchObject({ action: 'call_119' });
  respond({ reply: '…', handled_by: 'safety', conversation_id: 'c_1', action: 'call_112' });
  await expect(sendTurn('u_123', '…', 'm_3', null)).resolves.toMatchObject({ action: null });
});

it('message_id는 A 규칙(영문·숫자·_·- 64자까지)에 맞고 매번 다름', () => {
  const a = newMessageId();
  expect(a).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
  expect(newMessageId()).not.toBe(a);
});

it('119·109는 번호가 있고, 보호자는 아직 번호를 모름', () => {
  expect(callNumber('call_119')).toBe('119');
  expect(callNumber('call_109')).toBe('109');
  expect(callNumber('call_guardian')).toBeNull();
});

it('경고(warning)는 아는 종류·버튼만 (모르는 버튼은 빼고, 하나도 없으면 경고 화면을 띄우지 않음)', async () => {
  const base = { reply: '잠깐만요.', handled_by: 'safety', conversation_id: 'c_1', action: null };
  respond({ ...base, warning: { type: 'fraud', choices: ['guardian_check_requested', 'pay_now', 'dismissed'] } });
  await expect(sendTurn('u_123', '…', 'm_4', null)).resolves.toMatchObject({
    warning: { type: 'fraud', choices: ['guardian_check_requested', 'dismissed'] },
  });
  respond({ ...base, warning: { type: 'fraud', choices: ['pay_now'] } });
  await expect(sendTurn('u_123', '…', 'm_5', null)).resolves.toMatchObject({ warning: null });
  respond({ ...base, warning: { type: 'other', choices: ['dismissed'] } });
  await expect(sendTurn('u_123', '…', 'm_6', null)).resolves.toMatchObject({ warning: null });
  respond(base); // 예전 A (warning 칸 없음)
  await expect(sendTurn('u_123', '…', 'm_7', null)).resolves.toMatchObject({ warning: null });
});

it('경고 화면 버튼은 safety-choice로 보내고, 기다리는 경고가 없으면(409) null', async () => {
  const fetch = respond({
    reply: '119에 연결해 드릴게요.',
    handled_by: 'safety',
    conversation_id: 'c_1',
    action: 'call_119',
    warning: null,
  });
  await expect(sendChoice('u_123', 'call_119_requested', 'm_b1')).resolves.toMatchObject({ action: 'call_119' });
  const [url, init] = fetch.mock.calls[0];
  expect(url).toBe(`${Api.companion}/conversation/safety-choice`);
  expect(JSON.parse(init.body)).toEqual({ user_id: 'u_123', choice: 'call_119_requested', message_id: 'm_b1' });

  globalThis.fetch = jest.fn().mockResolvedValue({
    ok: false,
    status: 409,
    json: async () => ({ error: { code: 'NO_WARNING', message: '대답을 기다리는 경고가 없습니다' } }),
  });
  await expect(sendChoice('u_123', 'dismissed', 'm_b2')).resolves.toBeNull();
  globalThis.fetch = jest.fn().mockResolvedValue({
    ok: false,
    status: 409,
    json: async () => ({ error: { code: 'CHOICE_NOT_OFFERED', message: '지금 경고에 없는 선택입니다' } }),
  });
  await expect(sendChoice('u_123', 'helpline_109', 'm_b4')).resolves.toBeNull();
  globalThis.fetch = jest.fn().mockResolvedValue({ ok: false, status: 500, json: async () => null });
  await expect(sendChoice('u_123', 'dismissed', 'm_b3')).rejects.toMatchObject({ status: 500 });
});

it('할 일 확인 카드(T5)와 끝난 카드 결과를 앱 모양으로, 모르는 단계·결과는 버림', async () => {
  const base = { reply: '…', handled_by: 'todos', conversation_id: 'c_1', action: null, warning: null };
  const card = {
    card_id: 'tc_1',
    stage: 'confirm',
    title: '치과 예약',
    date: '2026-11-29',
    date_phrase: '내일',
    time_phrase: '오후 3시 반',
    repeat_phrase: null,
    more: true,
  };
  respond({
    ...base,
    todo_card: card,
    todo_result: { card_id: 'tc_0', result: 'already', existing_todo_id: 't_7' },
  });
  await expect(sendTurn('u_123', '…', 'm_1', null)).resolves.toMatchObject({
    todoCard: {
      cardId: 'tc_1',
      stage: 'confirm',
      title: '치과 예약',
      date: '2026-11-29',
      datePhrase: '내일',
      timePhrase: '오후 3시 반',
      repeatPhrase: null,
      more: true,
    },
    todoResult: { cardId: 'tc_0', result: 'already', existingTodoId: 't_7', todoId: null, reminder: false },
  });
  respond({ ...base, todo_card: { ...card, stage: 'other' }, todo_result: { card_id: 'tc_0', result: 'maybe' } });
  // 모르는 단계면 카드는 그리지 않지만 card_id는 둠 (다음 말에 실어 보내 말로는 대답할 수 있게)
  await expect(sendTurn('u_123', '…', 'm_2', null)).resolves.toMatchObject({
    todoCard: null,
    todoCardId: 'tc_1',
    todoResult: null,
  });
});

it('카드 버튼은 todo-answer로 보내고, 지난 카드면(409 CARD_GONE) null', async () => {
  const fetch = respond({ reply: '등록해 두었어요.', handled_by: 'todos', conversation_id: 'c_1', action: null });
  await expect(sendTodoAnswer('u_123', 'tc_1', 'yes', 'm_c1')).resolves.toMatchObject({ reply: '등록해 두었어요.' });
  const [url, init] = fetch.mock.calls[0];
  expect(url).toBe(`${Api.companion}/conversation/todo-answer`);
  expect(JSON.parse(init.body)).toEqual({ user_id: 'u_123', card_id: 'tc_1', answer: 'yes', message_id: 'm_c1' });

  globalThis.fetch = jest.fn().mockResolvedValue({
    ok: false,
    status: 409,
    json: async () => ({ error: { code: 'CARD_GONE', message: '대답을 기다리는 카드가 아닙니다' } }),
  });
  await expect(sendTodoAnswer('u_123', 'tc_1', 'no', 'm_c2')).resolves.toBeNull();
  globalThis.fetch = jest.fn().mockResolvedValue({ ok: false, status: 500, json: async () => null });
  await expect(sendTodoAnswer('u_123', 'tc_1', 'no', 'm_c3')).rejects.toMatchObject({ status: 500 });
});
