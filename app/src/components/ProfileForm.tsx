import { useState } from 'react';
import { StyleSheet, TextInput, View, type TextInputProps } from 'react-native';

import { searchRegions, type Profile, type ProfileFields, type Region } from '@/api/b';
import { BigButton } from '@/components/BigButton';
import { OptionButton } from '@/components/OptionButton';
import { Txt } from '@/components/Txt';
import { Colors, FontSize, MinTouch, Spacing } from '@/constants/theme';

export const NEED_NAME = '성함을 적어 주세요.';
export const BAD_YEAR = '태어난 해는 네 자리 숫자로 적어 주세요. 예: 1948';
export const NO_REGION = '찾는 동네가 없어요. 동 이름만 적어 보세요. 예: 역삼';
export const SEARCH_FAILED = '동네를 찾지 못했어요. 잠시 뒤 다시 눌러 주세요.';

/** 호칭을 비워 두면 이름에 "님"을 붙여 부름 (보호자 화면 규칙과 같음, docs/screens/guardian.md) */
export const defaultCall = (name: string) => `${name.trim()} 님`;

/** 적은 값을 B에 보낼 모양으로. 틀리면 어르신께 보여 줄 말 */
export function checkProfile(
  input: { name: string; displayName: string; birthYear: string; region: Region | null },
  thisYear = new Date().getFullYear(),
): ProfileFields | string {
  const name = input.name.trim();
  if (!name) return NEED_NAME;
  const year = input.birthYear.trim();
  if (year && (!/^\d{4}$/.test(year) || Number(year) < 1900 || Number(year) > thisYear)) return BAD_YEAR;
  return {
    name,
    displayName: input.displayName.trim() || defaultCall(name),
    birthYear: year ? Number(year) : null,
    regionCode: input.region?.code ?? null,
  };
}

type Props = {
  initial?: Profile;
  submitLabel: string;
  /** 저장. 실패하면 어르신께 보여 줄 말을 throw */
  onSubmit: (fields: ProfileFields) => Promise<void>;
};

/**
 * 가입(#39)과 프로필 고치기에 같이 쓰는 칸들: 성함, 부를 호칭, 태어난 해, 사는 동네.
 * 글자는 크게, 칸마다 무엇을 적는지 위에 적어 둠 (흐린 안내 글자만으로 두지 않음).
 */
export function ProfileForm({ initial, submitLabel, onSubmit }: Props) {
  const [name, setName] = useState(initial?.name ?? '');
  const [displayName, setDisplayName] = useState(
    initial && initial.displayName !== defaultCall(initial.name) ? initial.displayName ?? '' : '',
  );
  const [birthYear, setBirthYear] = useState(initial?.birthYear ? String(initial.birthYear) : '');
  const [region, setRegion] = useState<Region | null>(
    initial?.regionCode ? { code: initial.regionCode, name: initial.regionName ?? initial.regionCode } : null,
  );
  const [query, setQuery] = useState('');
  const [found, setFound] = useState<Region[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const search = async () => {
    if (!query.trim()) return;
    setBusy(true);
    setMessage(null);
    try {
      const regions = await searchRegions(query.trim());
      setFound(regions);
      if (regions.length === 0) setMessage(NO_REGION);
    } catch {
      setMessage(SEARCH_FAILED);
    } finally {
      setBusy(false);
    }
  };

  const submit = async () => {
    const checked = checkProfile({ name, displayName, birthYear, region });
    if (typeof checked === 'string') {
      setMessage(checked);
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      await onSubmit(checked);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const field = (label: string, value: string, onChange: (v: string) => void, extra: TextInputProps = {}) => (
    <>
      <Txt variant="large">{label}</Txt>
      <TextInput
        value={value}
        onChangeText={onChange}
        accessibilityLabel={label}
        placeholderTextColor={Colors.textSecondary}
        maxFontSizeMultiplier={1.6}
        style={styles.input}
        {...extra}
      />
    </>
  );

  return (
    <>
      {field('성함', name, setName, { placeholder: '예: 김영자', maxLength: 20, autoComplete: 'name' })}
      {field('어떻게 불러 드릴까요?', displayName, setDisplayName, {
        placeholder: name.trim() ? defaultCall(name) : '예: 김영자 님',
        maxLength: 20,
      })}
      <Txt variant="secondary">비워 두시면 성함에 &quot;님&quot;을 붙여 불러요.</Txt>
      {field('태어난 해 (적지 않아도 돼요)', birthYear, setBirthYear, {
        placeholder: '예: 1948',
        keyboardType: 'number-pad',
        maxLength: 4,
      })}
      <Txt variant="large">사는 동네 (적지 않아도 돼요)</Txt>
      {region && (
        <View style={styles.row}>
          <Txt>{`지금: ${region.name}`}</Txt>
          <OptionButton label="동네 지우기" hint="사는 동네를 비웁니다" onPress={() => setRegion(null)} />
        </View>
      )}
      <TextInput
        value={query}
        onChangeText={setQuery}
        accessibilityLabel="동네 이름"
        placeholder="예: 역삼"
        placeholderTextColor={Colors.textSecondary}
        maxFontSizeMultiplier={1.6}
        maxLength={20}
        returnKeyType="search"
        onSubmitEditing={() => void search()}
        style={styles.input}
      />
      <BigButton label="동네 찾기" hint="적은 이름으로 동네를 찾습니다" disabled={busy} onPress={() => void search()} />
      {found?.map((r) => (
        <OptionButton
          key={r.code}
          label={r.name}
          selected={region?.code === r.code}
          hint="이 동네로 정합니다"
          onPress={() => setRegion(r)}
        />
      ))}
      {message && <Txt>{message}</Txt>}
      <BigButton label={submitLabel} disabled={busy} onPress={() => void submit()} />
    </>
  );
}

const styles = StyleSheet.create({
  input: {
    minHeight: MinTouch,
    borderWidth: 2,
    borderColor: Colors.inputBorder,
    borderRadius: 16,
    paddingHorizontal: Spacing.medium,
    fontSize: FontSize.large,
    color: Colors.text,
  },
  row: { gap: Spacing.small },
});

/** 다른 화면의 글자 칸도 같은 모양으로 (보호자 초대·수락, #40) */
export const inputStyle = styles.input;
