import { router } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Keyboard, StyleSheet, TextInput, View } from 'react-native';

import { Api } from '@/api/config';
import { fetchReportTime, saveReportTime } from '@/api/reportPreferences';
import { BigButton } from '@/components/BigButton';
import { LinkButton } from '@/components/LinkButton';
import { LoadFailed, Loading } from '@/components/LoadState';
import { OptionButton } from '@/components/OptionButton';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { Colors, FontSize, MinTouch, Spacing } from '@/constants/theme';
import { timePhrase } from '@/lib/speech';
import { useLoad } from '@/lib/useLoad';

export default function GuardianSettings() {
  const load = useCallback(() => fetchReportTime(Api.demoGuardianId), []);
  // 편집하거나 저장하는 동안에는 포커스 재조회로 입력을 덮어쓰지 않는다.
  const form = useRef<{ shown?: string | null; dirty: boolean }>({ dirty: false });
  const [version, setVersion] = useState(0);
  const onLoaded = useCallback((data: string | null) => {
    if (form.current.dirty || form.current.shown === data) return;
    form.current.shown = data;
    setVersion((v) => v + 1);
  }, []);
  const onEdit = useCallback(() => {
    form.current.dirty = true;
  }, []);
  const [state, reload] = useLoad(load, onLoaded);
  const onSave = useCallback((time: string | null) => {
    form.current = { dirty: false, shown: time };
    reload();
  }, [reload]);

  return (
    <Screen keyboardShouldPersistTaps="handled">
      <Txt variant="title">요약 받는 시간</Txt>
      {state.status === 'loading' && <Loading />}
      {state.status === 'error' && <LoadFailed onRetry={reload} />}
      {state.status === 'ok' && <ReportTimeForm key={version} initialTime={state.data} onEdit={onEdit} onSave={onSave} />}
      <LinkButton label="보호자 홈" onPress={() => router.canGoBack() ? router.back() : router.replace('/guardian')} />
    </Screen>
  );
}

function ReportTimeForm({
  initialTime,
  onEdit,
  onSave,
}: {
  initialTime: string | null;
  onEdit: () => void;
  onSave: (time: string | null) => void;
}) {
  const [initialHour, initialMinute] = (initialTime ?? '21:00').split(':').map(Number);
  const [useDefault, setUseDefault] = useState(initialTime === null);
  const [pm, setPm] = useState(initialHour >= 12);
  const [hour, setHour] = useState(String(initialHour % 12 || 12));
  const [minute, setMinute] = useState(String(initialMinute));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');

  const hour12 = Number(hour);
  const minuteNumber = Number(minute);
  const hour24 = (hour12 % 12) + (pm ? 12 : 0);
  const timeValid = hour12 >= 1 && hour12 <= 12 && minute !== '' && minuteNumber <= 59;

  function update(change: () => void) {
    if (saving) return;
    change();
    onEdit();
    setMessage('');
  }

  async function save() {
    if (!useDefault && !timeValid) {
      setMessage('시는 1부터 12까지, 분은 0부터 59까지 적어 주세요.');
      return;
    }
    const time = useDefault ? null : [hour24, minuteNumber].map((part) => String(part).padStart(2, '0')).join(':');
    Keyboard.dismiss();
    onEdit();
    setSaving(true);
    setMessage('');
    try {
      await saveReportTime(Api.demoGuardianId, time);
      onSave(time);
      setMessage('저장했어요.');
    } catch {
      setMessage('저장하지 못했어요. 다시 눌러 주세요.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <Txt>기본은 어르신 요약 시간이에요. 따로 정한 시간이 없으면 오후 9시예요.</Txt>
      <Txt>무료 요약은 일요일 오후 9시 이후에 받아요.</Txt>
      <OptionButton label="기본 시간에 받기" selected={useDefault} onPress={() => update(() => setUseDefault(true))} />
      <OptionButton label="받는 시간 고르기" selected={!useDefault} onPress={() => update(() => setUseDefault(false))} />
      {!useDefault && (
        <>
          <Txt>기본 시간보다 이르면 다음 날로 예약돼요.</Txt>
          <Txt>방해 금지 시간과 겹치면 방해 금지가 끝난 뒤에 받아요. 기본 방해 금지 시간은 밤 10시부터 오전 7시까지예요.</Txt>
          {timeValid && <Txt variant="large">{timePhrase(hour24, minuteNumber)}</Txt>}
          <View style={styles.row}>
            <OptionButton label="오전" selected={!pm} onPress={() => update(() => setPm(false))} />
            <OptionButton label="오후" selected={pm} onPress={() => update(() => setPm(true))} />
          </View>
          <View style={styles.row}>
            <TextInput
              accessibilityLabel="시"
              style={styles.input}
              keyboardType="number-pad"
              maxLength={2}
              value={hour}
              editable={!saving}
              onChangeText={(text) => update(() => setHour(text.replace(/[^0-9]/g, '')))}
            />
            <Txt>시</Txt>
            <TextInput
              accessibilityLabel="분"
              style={styles.input}
              keyboardType="number-pad"
              maxLength={2}
              value={minute}
              editable={!saving}
              onChangeText={(text) => update(() => setMinute(text.replace(/[^0-9]/g, '')))}
            />
            <Txt>분</Txt>
          </View>
        </>
      )}
      <BigButton label={saving ? '저장 중이에요' : '저장하기'} disabled={saving} onPress={() => void save()} />
      <View accessibilityLiveRegion="polite">{!!message && <Txt>{message}</Txt>}</View>
    </>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: Spacing.small },
  input: {
    minWidth: MinTouch,
    minHeight: MinTouch,
    paddingHorizontal: Spacing.medium,
    borderColor: Colors.inputBorder,
    borderWidth: 1,
    borderRadius: 12,
    color: Colors.text,
    fontSize: FontSize.large,
  },
});
