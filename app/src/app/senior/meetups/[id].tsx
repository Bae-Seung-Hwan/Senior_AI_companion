import { router, Stack, useLocalSearchParams } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { AccessibilityInfo } from 'react-native';

import { fetchMeetup, joinMeetup, leaveMeetup, type MeetupDetail } from '@/api/b';
import { Api } from '@/api/config';
import { ApiError } from '@/api/http';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import {
  cannotJoin,
  CLOSED,
  detailSpeech,
  FULL,
  HOST_GONE,
  JOIN_FAILED,
  JOINED,
  LEAVE_FAILED,
  LEFT,
  MEETUP_GONE,
  meetupWhen,
  SAFETY_NOTICE,
  seatsText,
  UNSURE,
} from '@/lib/meetups';
import { firstParam } from '@/lib/params';
import { todayIn } from '@/lib/speech';
import { useDayReload } from '@/lib/useDayReload';
import { useLoad } from '@/lib/useLoad';
import { useReadAloud } from '@/lib/useReadAloud';

/**
 * M2 모임 상세 (#55, `docs/screens/senior-meetups.md`). 버튼 하나로 참여, 취소는 한 번 더 물음.
 * 첫 만남은 공공장소에서 하시라는 안내를 참여 버튼 위에 늘 둡니다.
 */
export default function MeetupScreen() {
  const id = firstParam(useLocalSearchParams<{ id: string | string[] }>().id);
  const userId = Api.demoSeniorId;
  const load = useCallback(() => fetchMeetup(userId, id), [userId, id]);
  // 방금 누른 결과. 다시 받은 값이 오면 지움 (다시 받기가 실패해도 누른 결과는 보이게)
  const [changed, setChanged] = useState<Pick<MeetupDetail, 'isMember' | 'joinedCount'> | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const say = useCallback((text: string) => {
    setMessage(text);
    AccessibilityInfo.announceForAccessibility(text);
  }, []);
  // 누른 뒤 다시 받기를 기다리는 일. sure: B가 됐다고 답함. 아니면 다시 받은 상태로 됐는지 정함
  const pending = useRef<{ join: boolean; sure: boolean } | null>(null);
  const onLoaded = useCallback((data: MeetupDetail | null) => {
    setChanged(null);
    const p = pending.current;
    pending.current = null;
    const matches = p !== null && (data?.isMember ?? false) === p.join;
    // 지금 상태와 다른 옛 말을 남기지 않음 ("자리가 다 찼어요" 아래에 참여 버튼이 나오지 않게)
    if (!p || (p.sure && !matches)) setMessage(null);
    else if (!p.sure) say(p.join ? (matches ? JOINED : JOIN_FAILED) : matches ? LEFT : LEAVE_FAILED);
  }, [say]);
  const [state, reload] = useLoad(load, onLoaded);
  useDayReload(reload);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);
  const { reading, toggle } = useReadAloud();

  const change = async (join: boolean) => {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    setMessage(null);
    pending.current = null;
    try {
      const joinedCount = await (join ? joinMeetup : leaveMeetup)(userId, id);
      setChanged({ isMember: join, joinedCount });
      setAsking(false);
      say(join ? JOINED : LEFT);
      pending.current = { join, sure: true };
    } catch (e) {
      const code = e instanceof ApiError ? e.code : '';
      if (code === 'MEETUP_FULL') say(FULL);
      else if (code === 'MEETUP_CLOSED') say(CLOSED);
      else if (code === 'MEETUP_NOT_FOUND') {
        // 취소할 참여 기록이 없음 = 앞서 누른 취소가 이미 됨. 참여면 다시 받아 안내 화면으로
        if (!join) {
          say(LEFT);
          pending.current = { join, sure: true };
        }
      } else {
        setMessage(UNSURE);
        pending.current = { join, sure: false };
      }
      setAsking(false);
    } finally {
      // 됐든 안 됐든 지금 상태를 다시 받음
      reload();
      sending.current = false;
      setBusy(false);
    }
  };

  const body = () => {
    if (state.status === 'loading') return <Loading />;
    if (state.status === 'error') return <LoadFailed onRetry={reload} />;
    if (!state.data) {
      return (
        <>
          {message && <Txt variant="large">{message}</Txt>}
          <Txt variant="large">{MEETUP_GONE}</Txt>
          <BigButton label="동네 모임으로" onPress={() => router.dismissTo('/senior/meetups')} />
        </>
      );
    }
    const m = { ...state.data, ...changed };
    const today = todayIn();
    const reason = cannotJoin(m);
    return (
      <>
        <BigButton
          label={reading ? '그만 읽기' : '🔊 읽어 주기'}
          hint="이 모임을 소리로 읽어 드립니다"
          onPress={() => toggle(detailSpeech(m, today))}
        />
        <Txt variant="title">{m.title}</Txt>
        <Card>
          <Txt variant="secondary">언제</Txt>
          <Txt variant="large">{meetupWhen(m, today)}</Txt>
          <Txt variant="secondary">어디서</Txt>
          <Txt variant="large">{m.placeName}</Txt>
          <Txt variant="secondary">{m.regionName}</Txt>
          <Txt>{seatsText(m)}</Txt>
        </Card>
        {!m.hostActive && <Txt variant="large">{HOST_GONE}</Txt>}
        <Txt>{SAFETY_NOTICE}</Txt>
        {message && <Txt variant="large">{message}</Txt>}
        {m.isHost ? (
          <Txt variant="large">내가 연 모임이에요.</Txt>
        ) : m.isMember ? (
          asking ? (
            <>
              <Txt variant="large">참여를 취소할까요?</Txt>
              <BigButton label="네, 취소할게요" hint={`${m.title}, 참여를 취소합니다`} disabled={busy}
                onPress={() => void change(false)} />
              <BigButton label="아니요, 갈게요" hint="참여를 그대로 둡니다" tone="soft" disabled={busy}
                onPress={() => { setAsking(false); setMessage(null); }} />
            </>
          ) : (
            <>
              {!message && <Txt variant="ok">참여하기로 한 모임이에요.</Txt>}
              <BigButton label="참여 취소하기" hint="취소할지 한 번 더 묻습니다" tone="soft"
                onPress={() => { setAsking(true); setMessage(null); }} />
            </>
          )
        ) : reason ? (
          reason !== message && <Txt variant="large">{reason}</Txt>
        ) : (
          <BigButton label="참여할게요" hint={`${m.title}에 참여합니다`} disabled={busy} onPress={() => void change(true)} />
        )}
      </>
    );
  };

  return (
    <>
      <Stack.Screen options={{ title: '모임' }} />
      <Screen>{body()}</Screen>
    </>
  );
}
