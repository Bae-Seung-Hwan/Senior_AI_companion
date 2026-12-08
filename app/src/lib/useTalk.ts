import { useCallback, useEffect, useRef, useState } from 'react';

import {
  type CallAction,
  type SafetyChoice,
  sendChoice,
  sendTurn,
  type TurnReply,
  type Warning,
} from '@/api/companion';
import { ApiError } from '@/api/http';
import { openDialer } from '@/lib/call';
import {
  callNumber,
  CHOICE_CALL,
  CHOICE_FAILED,
  CHOICE_LABEL,
  CHOICE_REJECTED,
  DIDNT_HEAR,
  GUARDIAN_NO_NUMBER,
  LISTEN_FAILED,
  MIC_DENIED,
  newMessageId,
  NO_RECOGNIZER,
  NOT_UNDERSTOOD,
  SEND_FAILED,
  SPEECH_RATE,
} from '@/lib/talk';
import { type Listening, listen } from '@/voice/recognizer';
import { speak, stopSpeaking } from '@/voice/speaker';

/** 지금 하는 일. 화면의 큰 버튼과 안내 글자가 이것으로 바뀜 */
export type Phase = 'idle' | 'listening' | 'thinking' | 'speaking';

export type Turn = { id: number; who: 'senior' | 'ai'; text: string };

type Unsent = { text: string; messageId: string };

/**
 * 대화 화면(#19) 한 차례: 말하기 → 기기 STT → A `POST /conversation/turns` → 답을 기기 TTS로 읽기.
 *
 * - 듣는 중에 "다 말했어요"를 누르면 들은 데까지로 끝냄. 말이 멈추면 기기가 알아서 끝냄
 * - 읽는 중에 말하기를 누르면 읽기를 멈추고 바로 들음 (어르신이 끝까지 기다리지 않아도 되게)
 * - A에 못 보내면 그 말을 들고 있다가 "다시 보내기"로 **같은 message_id**로 보냄 (A가 두 번 처리하지 않음)
 * - A가 전화를 걸어 달라고 하면(action) 답을 다 읽은 뒤 전화 앱을 엶. 번호가 이미 눌린 채로 열려서
 *   통화 버튼은 어르신이 누름. 전화 버튼은 **A의 다음 답이 올 때까지** 남겨 둠 (다시 걸 수 있게).
 *   A는 action을 한 번만 보내서, 말하기를 눌렀다고 지우면 다시 받을 길이 없음 (답을 다 듣기 전에 누른 경우 등)
 * - A가 사기·응급 경고를 하면(warning) 경고 화면(#27)을 띄움. 버튼(choose)이나 말로 고르면 A가 warning을 비워 닫힘.
 *   경고 말은 평소처럼 소리로 읽음 (화면과 음성이 함께)
 */
export function useTalk(userId: string) {
  const [phase, setPhase] = useState<Phase>('idle');
  const [turns, setTurns] = useState<Turn[]>([]);
  const [partial, setPartial] = useState('');
  /** A가 아니라 앱이 한 말 (못 들음, 못 보냄 등). 화면에서 대화와 따로 보여 줌 */
  const [notice, setNotice] = useState<string | null>(null);
  const [unsent, setUnsent] = useState<Unsent | null>(null);
  const [call, setCall] = useState<CallAction | null>(null);
  const [warning, setWarning] = useState<Warning | null>(null);
  /**
   * 경고 화면에 보일 경고 말. 경고 중에 한 다른 말(말벗 답 등)로 바뀌지 않게 따로 둠.
   * A가 경고를 처음 하거나 다시 알릴 때(handled_by safety)만 바꿈
   */
  const [warningSaid, setWarningSaid] = useState<string | null>(null);
  /** 응답을 못 받은 버튼 선택. 같은 버튼을 다시 누르면 같은 message_id로 (A가 두 번 보내지 않고 앞서 정한 action을 줌) */
  const unsentChoice = useRef<{ choice: SafetyChoice; messageId: string } | null>(null);

  /** A의 답에 따라 경고 화면을 맞춤 */
  const showWarning = useCallback((answer: TurnReply) => {
    setWarning(answer.warning);
    if (!answer.warning) setWarningSaid(null);
    else if (answer.handledBy === 'safety' && answer.reply) setWarningSaid(answer.reply);
  }, []);

  const alive = useRef(true);
  const listening = useRef<Listening | null>(null);
  const nextId = useRef(1);
  /** 어르신이 새로 누를 때마다 1씩. 늦게 끝난 앞 읽기가 지금 상태(듣는 중 등)를 덮지 않게 */
  const press = useRef(0);
  /**
   * 듣는 중이거나 A의 답을 기다리는 중. phase(화면 상태)는 다시 그린 뒤에야 바뀌어서,
   * 손이 떨려 두 번 눌리면 둘 다 통과해 같은 말이 다른 message_id로 두 번 가므로 이걸로 막음
   */
  const busy = useRef(false);

  useEffect(() => {
    alive.current = true;
    return () => {
      // 화면을 떠나면 듣기·읽기를 멈춤 (다른 화면에서 말소리가 계속 나지 않게)
      alive.current = false;
      listening.current?.cancel();
      stopSpeaking();
    };
  }, []);

  const addTurn = useCallback((who: Turn['who'], text: string) => {
    const id = nextId.current++;
    setTurns((ts) => [...ts, { id, who, text }]);
  }, []);

  /**
   * 소리로 읽음. 읽는 동안 phase는 speaking.
   * 끝까지 읽었으면 true. 그사이 어르신이 말하기 등을 눌렀으면 false (상태를 건드리지 않음)
   */
  const say = useCallback(async (text: string) => {
    const mine = press.current;
    if (!alive.current) return false;
    setPhase('speaking');
    // 화면 읽기 도구(announceForAccessibility)에는 보내지 않음: TTS가 이미 읽어서 두 목소리가 겹침
    await speak(text, SPEECH_RATE);
    const current = alive.current && press.current === mine;
    if (current) setPhase('idle');
    return current;
  }, []);

  const tell = useCallback(
    async (text: string) => {
      setNotice(text);
      await say(text);
    },
    [say],
  );

  const placeCall = useCallback(async (action: CallAction) => {
    const number = callNumber(action);
    if (!number) {
      setNotice(GUARDIAN_NO_NUMBER);
      return;
    }
    const problem = await openDialer(number);
    if (problem && alive.current) setNotice(problem);
  }, []);

  const send = useCallback(
    async ({ text, messageId }: Unsent) => {
      setPhase('thinking');
      setUnsent(null);
      let answer;
      try {
        answer = await sendTurn(userId, text, messageId);
      } catch (e) {
        busy.current = false;
        if (!alive.current) return;
        if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
          await tell(NOT_UNDERSTOOD);
        } else {
          // 시간 초과·연결 실패·5xx: A가 처리했을 수도 있어서 같은 message_id로만 다시 보냄
          setUnsent({ text, messageId });
          await tell(SEND_FAILED);
        }
        return;
      }
      busy.current = false;
      if (!alive.current) return;
      addTurn('ai', answer.reply);
      setCall(answer.action);
      showWarning(answer);
      // 말로 대답한 뒤에는 못 보낸 버튼의 message_id를 쓰지 않음 (그 경고는 끝났거나 바뀌었을 수 있어서,
      // 다시 쓰면 A가 지난 답을 돌려주고 새 경고에 대한 선택은 B에 가지 않음)
      unsentChoice.current = null;
      const heardAll = await say(answer.reply);
      // 119·109는 다 읽은 뒤 바로 전화 앱을 엶 (읽는 중에 말하기를 누르셨으면 열지 않고 버튼만). 보호자는 번호가 없어서 버튼으로 안내만
      if (heardAll && answer.action && answer.action !== 'call_guardian') await placeCall(answer.action);
    },
    [userId, addTurn, say, tell, placeCall, showWarning],
  );

  /** 큰 버튼 "말하기" */
  const startListening = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    press.current++;
    stopSpeaking();
    setNotice(null);
    setUnsent(null);
    // call은 지우지 않음: send()가 A의 다음 답으로 바꿈
    setPartial('');
    setPhase('listening');
    const l = listen({ onPartial: (t) => alive.current && setPartial(t) });
    listening.current = l;
    const heard = await l.result;
    listening.current = null;
    if (!alive.current) return;
    setPartial('');
    if (heard.kind !== 'text') busy.current = false; // 'text'면 send가 답을 받은 뒤 풂
    switch (heard.kind) {
      case 'text':
        addTurn('senior', heard.text);
        await send({ text: heard.text, messageId: newMessageId() });
        return;
      case 'silence':
        return tell(DIDNT_HEAR);
      case 'denied':
        return tell(MIC_DENIED);
      case 'unavailable':
        return tell(NO_RECOGNIZER);
      case 'failed':
        return tell(LISTEN_FAILED);
      case 'cancelled':
        setPhase('idle');
        return;
    }
  }, [addTurn, send, tell]);

  /**
   * 경고 화면 버튼. A가 B에 어르신의 선택을 보내고 답(들려 드릴 말·전화)을 줌.
   * 전화를 거는 버튼은 A에 못 보내도 전화 앱을 바로 엶 (급할 때 서버를 기다리지 않게)
   */
  const choose = useCallback(
    async (choice: SafetyChoice) => {
      if (busy.current) return;
      busy.current = true;
      press.current++;
      stopSpeaking();
      setNotice(null);
      setUnsent(null);
      const prev = unsentChoice.current;
      const retry = prev !== null && prev.choice === choice;
      const messageId = retry ? prev.messageId : newMessageId();
      unsentChoice.current = { choice, messageId };
      if (!retry) addTurn('senior', CHOICE_LABEL[choice]); // 다시 누른 것은 대화에 또 쌓지 않음
      setPhase('thinking');
      let answer;
      try {
        answer = await sendChoice(userId, choice, messageId);
      } catch (e) {
        busy.current = false;
        if (!alive.current) return;
        // 4xx는 같은 요청을 다시 보내도 같음 → 다시 누르라고 하지 않고 말로 대답해 달라고
        const rejected = e instanceof ApiError && e.status >= 400 && e.status < 500;
        if (rejected) unsentChoice.current = null;
        // 경고 화면은 그대로 (시간 초과·5xx면 다시 누를 때 같은 message_id로 보냄)
        const action = CHOICE_CALL[choice];
        if (action) {
          setCall(action);
          setPhase('idle');
          await placeCall(action);
        } else {
          await tell(rejected ? CHOICE_REJECTED : CHOICE_FAILED);
        }
        return;
      }
      busy.current = false;
      unsentChoice.current = null;
      if (!alive.current) return;
      if (answer === null) {
        // 기다리는 경고가 없거나 바뀜 (이미 말로 고르셨거나 대화가 끝남). 그래도 전화를 고르셨으면 엶
        setWarning(null);
        setWarningSaid(null);
        setPhase('idle');
        const action = CHOICE_CALL[choice];
        if (action) {
          setCall(action);
          await placeCall(action);
        }
        return;
      }
      if (answer.reply) addTurn('ai', answer.reply);
      setCall(answer.action);
      showWarning(answer);
      let heardAll = true;
      if (answer.reply) heardAll = await say(answer.reply);
      else setPhase('idle');
      // 버튼은 어르신이 직접 고른 것이라 보호자 전화도 바로 시도 (번호가 없으면 안내). 읽는 중에 다른 걸 누르셨으면 버튼만
      if (heardAll && answer.action) await placeCall(answer.action);
    },
    [userId, addTurn, say, tell, placeCall, showWarning],
  );

  /** "다 말했어요" */
  const stopListening = useCallback(() => listening.current?.stop(), []);

  /** "다시 듣기": 마지막 AI 답을 다시 읽음 */
  const lastReply = [...turns].reverse().find((t) => t.who === 'ai')?.text ?? null;
  const replay = useCallback(async () => {
    if (phase !== 'idle' || !lastReply) return;
    press.current++;
    await say(lastReply);
  }, [phase, lastReply, say]);

  /** "다시 보내기" */
  const resend = useCallback(async () => {
    if (!unsent || busy.current) return;
    busy.current = true;
    press.current++;
    stopSpeaking();
    setNotice(null);
    await send(unsent);
  }, [unsent, send]);

  return {
    phase,
    turns,
    partial,
    notice,
    canResend: unsent !== null,
    canReplay: lastReply !== null,
    call,
    warning,
    warningSaid,
    choose,
    startListening,
    stopListening,
    replay,
    resend,
    placeCall,
  };
}
