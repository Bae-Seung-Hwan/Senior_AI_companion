import { router, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';

import {
  fetchInterests,
  fetchProfile,
  removeInterest,
  saveProfile,
  type Interest,
  type Profile,
  type ProfileFields,
} from '@/api/b';
import { Api } from '@/api/config';
import { ApiError } from '@/api/http';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { defaultCall, ProfileForm } from '@/components/ProfileForm';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { firstParam } from '@/lib/params';
import { useLoad } from '@/lib/useLoad';

export const SAVE_FAILED = '고치지 못했어요. 잠시 뒤 다시 눌러 주세요.';
export const NO_INTERESTS = '아직 없어요. 말벗과 이야기하다 좋아하신다고 하신 것이 여기에 생겨요.';
export const INTERESTS_FAILED = '좋아하시는 것을 불러오지 못했어요.';
export const REMOVE_FAILED = '지우지 못했어요. 잠시 뒤 다시 눌러 주세요.';

/**
 * 내 정보 탭 (#39, docs/screens/senior-profile.md P2). 성함·부를 호칭·태어난 해·사는 동네를 보고 고침.
 * 아래에 대화에서 모은 관심사를 보여 주고, 본인이 지움 (#53). 관심사를 못 불러와도 프로필은 보임.
 * 보호자 관리(초대·끊기)와 보여 줄 것 설정은 여기서 들어감.
 * user_id: 가입 직후에는 가입 화면이 넘겨 줌. 없으면 시연용 사용자 (앱 로그인이 생기면 토큰으로 바뀜)
 */
export default function SeniorProfile() {
  const { user_id: raw } = useLocalSearchParams<{ user_id?: string | string[] }>();
  const userId = firstParam(raw) || Api.demoSeniorId;
  const load = useCallback(() => fetchProfile(userId), [userId]);
  const [saved, setSaved] = useState<Profile | null>(null);
  const onLoaded = useCallback(() => setSaved(null), []);
  const [state, reload] = useLoad(load, onLoaded);
  const [editing, setEditing] = useState(false);
  const loadInterests = useCallback(() => fetchInterests(userId), [userId]);
  const [interestsLeft, setInterestsLeft] = useState<Interest[] | null>(null);
  const onInterests = useCallback(() => setInterestsLeft(null), []);
  const [interestState, reloadInterests] = useLoad(loadInterests, onInterests);
  // 잘못 눌러 지우지 않게 한 번 더 물음. 지우면 90일 동안 대화로 다시 들어오지 않음 (명세 2)
  const [asking, setAsking] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeFailed, setRemoveFailed] = useState(false);

  if (state.status === 'loading') return <Screen><Loading /></Screen>;
  if (state.status === 'error') return <Screen><LoadFailed onRetry={reload} /></Screen>;
  const p = saved ?? state.data;

  const save = async (fields: ProfileFields) => {
    try {
      setSaved(await saveProfile(userId, fields));
      setEditing(false);
    } catch {
      throw new Error(SAVE_FAILED);
    }
  };

  const remove = async (name: string, list: Interest[]) => {
    setRemoving(true);
    setRemoveFailed(false);
    try {
      setInterestsLeft(await removeInterest(userId, name));
      setAsking(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404 && e.code === 'NOT_FOUND') {
        setInterestsLeft((current) => (current ?? list).filter((interest) => interest.name !== name));
        setAsking(null);
      } else {
        setRemoveFailed(true);
      }
    } finally {
      setRemoving(false);
    }
  };

  const interests = () => {
    if (interestState.status === 'loading') return <Loading />;
    if (interestState.status === 'error') {
      return (
        <>
          <Txt>{INTERESTS_FAILED}</Txt>
          <BigButton label="좋아하시는 것 다시 불러오기" onPress={reloadInterests} />
        </>
      );
    }
    const list = interestsLeft ?? interestState.data;
    if (list.length === 0) return <Txt>{NO_INTERESTS}</Txt>;
    return list.map((i) => (
      <Card key={i.name}>
        <Txt variant="large">{i.name}</Txt>
        {i.originalText && <Txt variant="secondary">{`이렇게 말씀하셔서 넣었어요: "${i.originalText}"`}</Txt>}
        {asking === i.name ? (
          <>
            <Txt>{`"${i.name}" 지울까요? 지우면 이야기 중에 다시 나와도 한동안 넣지 않아요.`}</Txt>
            <BigButton label="네, 지울게요" hint={`${i.name} 지웁니다`} tone="urgent" disabled={removing}
              onPress={() => void remove(i.name, list)} />
            <BigButton label="그만두기" hint="지우지 않고 둡니다" disabled={removing}
              onPress={() => { setAsking(null); setRemoveFailed(false); }} />
            {removeFailed && <Txt>{REMOVE_FAILED}</Txt>}
          </>
        ) : (
          <BigButton label="지우기" hint={`${i.name}, 좋아하시는 것에서 지울지 묻습니다`} disabled={removing}
            onPress={() => { setAsking(i.name); setRemoveFailed(false); }} />
        )}
      </Card>
    ));
  };

  return (
    <Screen keyboardShouldPersistTaps="handled">
      {editing ? (
        <>
          <ProfileForm initial={p} submitLabel="저장하기" onSubmit={save} />
          <BigButton label="그만 고치기" hint="고친 것을 버리고 돌아갑니다" onPress={() => setEditing(false)} />
        </>
      ) : (
        <>
          <Card>
            <Txt variant="large">{`성함: ${p.name}`}</Txt>
            <Txt variant="large">{`부르는 말: ${p.displayName ?? defaultCall(p.name)}`}</Txt>
            <Txt variant="large">{`태어난 해: ${p.birthYear ? `${p.birthYear}년` : '안 적음'}`}</Txt>
            <Txt variant="large">{`사는 동네: ${p.regionName ?? '안 정함'}`}</Txt>
          </Card>
          <BigButton label="고치기" hint="성함·부르는 말·태어난 해·동네를 고칩니다" onPress={() => setEditing(true)} />
          <Txt variant="title">좋아하시는 것</Txt>
          <Txt variant="secondary">말벗과 이야기하며 알게 된 것이에요. 모임을 추천할 때 써요.</Txt>
          {interests()}
          <Txt variant="title">보호자</Txt>
          <LinkButton label="내 보호자" hint="보호자를 초대하거나 연결을 끊습니다" onPress={() => router.push('/senior/guardians')} />
          <LinkButton label="보호자에게 보여 줄 것" hint="일정·건강·기분을 보호자에게 보여 줄지 정합니다" onPress={() => router.push('/senior/sharing')} />
        </>
      )}
    </Screen>
  );
}
