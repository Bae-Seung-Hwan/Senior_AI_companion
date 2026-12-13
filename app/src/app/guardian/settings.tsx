import { router } from 'expo-router';
import { useCallback, useState } from 'react';
import { Keyboard, StyleSheet, TextInput, View } from 'react-native';

import { Api } from '@/api/config';
import { fetchReportTime, saveReportTime } from '@/api/reportPreferences';
import { BigButton } from '@/components/BigButton';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { Colors, FontSize, MinTouch, Spacing } from '@/constants/theme';
import { useLoad } from '@/lib/useLoad';

export default function GuardianSettings() {
  const load = useCallback(() => fetchReportTime(Api.demoGuardianId), []);
  const [state, reload] = useLoad(load);

  return (
    <Screen keyboardShouldPersistTaps="handled">
      <Txt variant="title">요약 받는 시간</Txt>
      {state.status === 'loading' && <Loading />}
      {state.status === 'error' && <LoadFailed onRetry={reload} />}
      {state.status === 'ok' && <ReportTimeForm key={state.data ?? 'default'} initialTime={state.data} />}
      <LinkButton label="보호자 홈" onPress={() => router.replace('/guardian')} />
    </Screen>
  );
}

function ReportTimeForm({ initialTime }: { initialTime: string | null }) {
  const [value, setValue] = useState(initialTime?.replace(':', '') ?? '');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');

  async function save() {
    if (value && !/^(?:[01][0-9]|2[0-3])[0-5][0-9]$/.test(value)) {
      setMessage('00시부터 23시 사이의 시간을 숫자 네 자리로 적어 주세요.');
      return;
    }
    Keyboard.dismiss();
    setSaving(true);
    setMessage('');
    try {
      await saveReportTime(Api.demoGuardianId, value ? `${value.slice(0, 2)}:${value.slice(2)}` : null);
      setMessage('저장했어요.');
    } catch {
      setMessage('저장하지 못했어요. 다시 눌러 주세요.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <Txt>밤 9시 반은 2130으로 적어 주세요. 비워 두거나 기본 시간보다 이르게 적으면 기본 시간에 받아요.</Txt>
      <TextInput
        accessibilityLabel="요약 받는 시간, 숫자 네 자리"
        style={styles.input}
        keyboardType="number-pad"
        maxLength={4}
        value={value}
        editable={!saving}
        onChangeText={(text) => {
          setValue(text.replace(/[^0-9]/g, ''));
          setMessage('');
        }}
      />
      <BigButton label={saving ? '저장 중이에요' : '저장하기'} disabled={saving} onPress={save} />
      <View accessibilityLiveRegion="polite">{!!message && <Txt>{message}</Txt>}</View>
    </>
  );
}

const styles = StyleSheet.create({
  input: {
    minHeight: MinTouch,
    paddingHorizontal: Spacing.medium,
    borderColor: Colors.border,
    borderWidth: 1,
    borderRadius: 12,
    color: Colors.text,
    fontSize: FontSize.large,
  },
});
