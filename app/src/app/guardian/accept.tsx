import { router, Stack, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { TextInput, type TextInputProps } from 'react-native';

import { acceptGuardianInvite, type AcceptedInvite } from '@/api/b';
import { ApiError } from '@/api/http';
import { BigButton } from '@/components/BigButton';
import { inputStyle } from '@/components/ProfileForm';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { Colors } from '@/constants/theme';
import { firstParam } from '@/lib/params';

export const NEED_CODE = '초대 코드를 적어 주세요.';
export const NEED_NAME = '이름을 적어 주세요.';
export const ACCEPT_FAILED = '연결하지 못했어요. 잠시 뒤 다시 눌러 주세요.';
/** B 오류 code → 보여 줄 말. 쓰였거나 지난 코드는 어르신께 새 코드를 받아야 함 */
export const ACCEPT_ERRORS: Record<string, string> = {
  INVITE_NOT_FOUND: '없는 초대 코드예요. 받은 코드를 다시 확인해 주세요.',
  INVITE_USED: '이미 쓴 초대 코드예요. 어르신께 새 코드를 받아 주세요.',
  INVITE_EXPIRED: '기간이 지난 초대 코드예요. 어르신께 새 코드를 받아 주세요.',
  ALREADY_LINKED: '이미 연결된 어르신이에요.',
  INVALID_REQUEST: '적은 내용을 확인해 주세요. 휴대폰 번호는 010-1234-5678처럼 적어 주세요.',
};

/**
 * 보호자 초대 수락 (#40, docs/screens/guardian.md G0). 어르신이 보낸 링크로 열리면 코드가 채워져 있음.
 * 처음이면 이름·번호를 적어 보호자로 가입하면서 연결. 연결할 어르신은 코드가 정함 (B가 확인).
 * 앱 로그인(#4 앱 쪽)이 붙기 전에는 B dev·mock이 새 보호자 계정을 만듦.
 */
export default function GuardianAccept() {
  const { code: raw } = useLocalSearchParams<{ code?: string | string[] }>();
  const [code, setCode] = useState(firstParam(raw));
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [done, setDone] = useState<AcceptedInvite | null>(null);

  if (done) {
    return (
      <Screen>
        <Stack.Screen options={{ title: '연결됐어요' }} />
        <Txt variant="title">연결됐어요</Txt>
        <Txt variant="large">{done.seniorName}</Txt>
        <Txt>하루 요약과 긴급 알림을 이 앱으로 받아요. 어르신은 언제든 연결을 끊을 수 있어요.</Txt>
        <BigButton label="보호자 홈으로" onPress={() => router.replace('/guardian')} />
      </Screen>
    );
  }

  const submit = async () => {
    if (!code.trim()) return setMessage(NEED_CODE);
    if (!name.trim()) return setMessage(NEED_NAME);
    setBusy(true);
    setMessage(null);
    try {
      setDone(await acceptGuardianInvite(code.trim(), { name: name.trim(), displayName: null, phone: phone.trim() || null }));
    } catch (e) {
      setMessage((e instanceof ApiError && ACCEPT_ERRORS[e.code]) || ACCEPT_FAILED);
    } finally {
      setBusy(false);
    }
  };

  const field = (label: string, value: string, onChange: (v: string) => void, extra: TextInputProps) => (
    <>
      <Txt variant="large">{label}</Txt>
      <TextInput value={value} onChangeText={onChange} accessibilityLabel={label}
        placeholderTextColor={Colors.textSecondary} maxFontSizeMultiplier={1.6} style={inputStyle} {...extra} />
    </>
  );

  return (
    <Screen keyboardShouldPersistTaps="handled">
      <Stack.Screen options={{ title: '보호자 초대 받기' }} />
      <Txt variant="title">어르신의 초대를 받으셨나요?</Txt>
      {field('초대 코드', code, setCode, { placeholder: '예: ABCD2345', autoCapitalize: 'characters', maxLength: 12 })}
      {field('내 이름', name, setName, { placeholder: '예: 김민수', maxLength: 20, autoComplete: 'name' })}
      {field('휴대폰 번호 (적지 않아도 돼요)', phone, setPhone, {
        placeholder: '예: 010-1234-5678',
        keyboardType: 'phone-pad',
        maxLength: 16,
      })}
      <Txt variant="secondary">
        번호를 적으면 연결된 어르신이 응급 때 이 번호로 전화할 수 있어요. 끄는 설정은 없어요.
      </Txt>
      {message && <Txt>{message}</Txt>}
      <BigButton label="연결하기" hint="초대한 어르신과 연결합니다" disabled={busy} onPress={() => void submit()} />
    </Screen>
  );
}
