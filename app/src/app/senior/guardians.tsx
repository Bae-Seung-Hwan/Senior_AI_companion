import * as Linking from 'expo-linking';
import { Stack, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';
import { Share, TextInput } from 'react-native';

import {
  createGuardianInvite,
  disconnectGuardian,
  fetchSeniorGuardians,
  type GuardianInvite,
  type SeniorGuardian,
} from '@/api/b';
import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LoadFailed, Loading } from '@/components/LoadState';
import { inputStyle } from '@/components/ProfileForm';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { Colors } from '@/constants/theme';
import { firstParam } from '@/lib/params';
import { timePhrase, wallClock } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

export const NO_GUARDIANS = '아직 연결된 보호자가 없어요. 아래에서 자녀분께 초대 코드를 보내 보세요.';
export const INVITE_FAILED = '초대 코드를 만들지 못했어요. 잠시 뒤 다시 눌러 주세요.';
export const DISCONNECT_FAILED = '연결을 끊지 못했어요. 잠시 뒤 다시 눌러 주세요.';

const guardianName = (g: SeniorGuardian) => g.displayName ?? g.relation ?? '보호자';

/** "12월 6일 오전 10시까지" (어르신 시각 그대로, speech.wallClock) */
export function untilLabel(iso: string): string {
  const c = wallClock(iso);
  if (!c) return '';
  const [, m, d] = c.date.split('-').map(Number);
  return `${m}월 ${d}일 ${timePhrase(c.hour, c.minute)}까지`;
}

/** 카톡 등으로 보낼 글. 앱이 있으면 링크로 바로 수락 화면이 열리고, 없으면 코드를 옮겨 적음 */
export function inviteMessage(invite: GuardianInvite): string {
  const link = Linking.createURL('/guardian/accept', { queryParams: { code: invite.code } });
  return [
    '[시니어 AI 동반자] 보호자로 초대합니다.',
    `앱에서 "초대받은 보호자"를 누르고 이 코드를 적어 주세요: ${invite.code}`,
    link,
    `${untilLabel(invite.expiresAt)} 한 번만 쓸 수 있어요.`,
  ].join('\n');
}

/**
 * 내 보호자 (#40, docs/screens/senior-profile.md P3). 연결된 보호자를 보고 끊음, 자녀에게 초대 코드를 보냄.
 * 보내기는 휴대폰의 공유 창(카카오톡·문자 등)을 씀. 끊으면 그 보호자는 바로 요약·알림을 못 봄.
 */
export default function SeniorGuardians() {
  const { user_id: raw } = useLocalSearchParams<{ user_id?: string | string[] }>();
  const userId = firstParam(raw) || Api.demoSeniorId;
  const load = useCallback(() => fetchSeniorGuardians(userId), [userId]);
  const [left, setLeft] = useState<SeniorGuardian[] | null>(null);
  const onLoaded = useCallback(() => setLeft(null), []);
  const [state, reload] = useLoad(load, onLoaded);
  const [asking, setAsking] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [relation, setRelation] = useState('');
  const [invite, setInvite] = useState<GuardianInvite | null>(null);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;
  const list = left ?? state.data;

  const disconnect = async (g: SeniorGuardian) => {
    setBusy(true);
    setMessage(null);
    try {
      setLeft(await disconnectGuardian(userId, g.guardianId));
      // reload가 해제 전에 시작된 조회를 무효화합니다.
      reload();
      setAsking(null);
    } catch {
      setMessage(DISCONNECT_FAILED);
    } finally {
      setBusy(false);
    }
  };

  const makeInvite = async () => {
    setBusy(true);
    setMessage(null);
    try {
      setInvite(await createGuardianInvite(userId, relation.trim() || null));
    } catch {
      setMessage(INVITE_FAILED);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen keyboardShouldPersistTaps="handled">
      <Stack.Screen options={{ title: '내 보호자' }} />
      {list.length === 0 && <Txt>{NO_GUARDIANS}</Txt>}
      {list.map((g) => (
        <Card key={g.guardianId}>
          <Txt variant="large">{guardianName(g)}</Txt>
          {g.relation && g.displayName && <Txt variant="secondary">{g.relation}</Txt>}
          {asking === g.guardianId ? (
            <>
              <Txt>{`${guardianName(g)}, 연결을 끊을까요? 끊으면 하루 요약과 긴급 알림을 더 받지 못해요.`}</Txt>
              <BigButton label="네, 끊을게요" hint={`${guardianName(g)}, 연결을 끊습니다`} tone="urgent"
                disabled={busy} onPress={() => void disconnect(g)} />
              <BigButton label="그만두기" hint="연결을 그대로 둡니다" disabled={busy} onPress={() => setAsking(null)} />
            </>
          ) : (
            <BigButton label="연결 끊기" hint={`${guardianName(g)}, 연결을 끊을지 묻습니다`} disabled={busy}
              onPress={() => { setAsking(g.guardianId); setMessage(null); }} />
          )}
        </Card>
      ))}

      <Txt variant="title">보호자 초대하기</Txt>
      {invite ? (
        <Card>
          <Txt variant="secondary">초대 코드</Txt>
          <Txt variant="title">{invite.code}</Txt>
          <Txt>{`${untilLabel(invite.expiresAt)} 한 번만 쓸 수 있어요.`}</Txt>
          <BigButton label="카카오톡 등으로 보내기" hint="휴대폰의 보내기 창을 엽니다"
            onPress={() => void Share.share({ message: inviteMessage(invite) })} />
          <BigButton label="다른 분 초대하기" hint="새 초대 코드를 만듭니다" onPress={() => { setInvite(null); setRelation(''); }} />
        </Card>
      ) : (
        <>
          <Txt variant="large">누구를 초대하시나요? (적지 않아도 돼요)</Txt>
          <TextInput
            value={relation}
            onChangeText={setRelation}
            accessibilityLabel="초대할 분과의 관계"
            placeholder="예: 딸"
            placeholderTextColor={Colors.textSecondary}
            maxFontSizeMultiplier={1.6}
            maxLength={20}
            style={inputStyle}
          />
          <BigButton label="초대 코드 만들기" hint="자녀분께 보낼 코드를 만듭니다" disabled={busy}
            onPress={() => void makeInvite()} />
        </>
      )}
      {message && <Txt>{message}</Txt>}
    </Screen>
  );
}
