import { router } from 'expo-router';
import { useRef, useState } from 'react';
import { AccessibilityInfo, StyleSheet, TextInput, View } from 'react-native';

import type { Repeat, TimeHint, TodoFields, TodoKind } from '@/api/b';
import { ApiError } from '@/api/http';
import { BigButton } from '@/components/BigButton';
import { LinkButton } from '@/components/LinkButton';
import { OptionButton } from '@/components/OptionButton';
import { Txt } from '@/components/Txt';
import { Colors, FontSize, MinTouch, Spacing } from '@/constants/theme';
import { dateLabel, HINT_NAME, repeatLabel, timePhrase, todayIn } from '@/lib/speech';
import { newRequestId } from '@/lib/todoDone';
import {
  addDays,
  alertLine,
  describe,
  duplicateLine,
  fullDateLabel,
  NO_ALERT,
  NOTHING_CHANGED,
  PAST_DATE,
  REPEAT_ENDED,
  SAVE_FAILED,
  SCHEDULE_RESTORED,
  savedSpoken,
  timeLabel,
} from '@/lib/todoText';

export type Step = 'what' | 'when' | 'time' | 'repeat';
type View_ = Step | 'choose' | 'confirm' | 'done' | 'unchanged';

/** 아직 다 고르지 않은 할 일 (손으로 추가할 때는 종류가 처음에 비어 있음) */
export type Draft = Omit<TodoFields, 'kind'> & { kind: TodoKind | null };

const ORDER: Step[] = ['what', 'when', 'time', 'repeat'];

const KIND_NAME: Record<TodoKind, string> = { medication: '약', appointment: '일정', task: '할 일' };
const HINTS: TimeHint[] = ['morning', 'noon', 'evening', 'bedtime'];
const WEEKDAYS = ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN'];
const WEEKDAY_NAME = ['월', '화', '수', '목', '금', '토', '일'];
const MINUTES = [0, 10, 20, 30, 40, 50];

type Props = {
  mode: 'add' | 'edit';
  initial: Draft;
  /** 고치기에서 바로 열 단계 (T1·T2 "시간 정하기"는 'time'). 없으면 추가는 처음부터, 고치기는 단계 고르기부터 */
  startStep?: Step;
  /**
   * 저장. requestId는 같은 내용을 다시 보낼 때만 같은 값. 실패하면 ApiError를 던짐.
   * reminder는 B가 폰으로 실제 알림을 보내는지 (false면 "알려 드려요"라고 하지 않음). 고치기에서 바뀐 게 없으면 'unchanged'
   */
  save: (draft: TodoFields, requestId: string) => Promise<{ nextAt: string | null; reminder: boolean } | 'unchanged'>;
};

/**
 * T3 고치기·손으로 추가 (#46, 구성안 T3). **한 화면에 질문 하나**.
 * 추가는 ① 무엇을 → ② 언제 → ③ 몇 시 → ④ 반복 → ⑤ 확인 차례로, 고치기는 바꿀 단계를 고르면 그 단계만 묻고 ⑤ 확인.
 * 확인에서 "아니요"를 누르면 바꿀 단계를 고르는 화면으로 갑니다 (처음부터 다시 묻지 않게).
 */
export function TodoWizard({ mode, initial, startStep, save }: Props) {
  const today = todayIn();
  const [draft, setDraft] = useState<Draft>(initial);
  const [view, setView] = useState<View_>(startStep ?? (mode === 'add' ? 'what' : 'choose'));
  // 추가하기 처음에만 단계를 차례로 감. 확인까지 한 번 가면 그 뒤로는 고친 단계 → 바로 확인
  const [linear, setLinear] = useState(mode === 'add' && !startStep);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<
    { kind: 'past' } | { kind: 'failed' } | { kind: 'ended' } | { kind: 'duplicate'; id: string | null } | null
  >(null);
  const [saved, setSaved] = useState<{ nextAt: string | null; reminder: boolean }>({ nextAt: null, reminder: false });
  // 같은 내용을 다시 보낼 때만 같은 request_id (명세 공통 규칙). 내용이 바뀌면 새로
  const request = useRef<{ key: string; id: string } | null>(null);

  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const complete = draft.kind !== null && draft.title.trim() !== '';
  const fields: TodoFields | null = complete ? { ...draft, kind: draft.kind!, title: draft.title.trim() } : null;

  // ⑤ 확인은 소리로도 읽음 (A 확인 질문과 같은 문장). 단계에서 고른 값은 아직 draft에 안 들어왔을 수 있어서 patch를 더해 읽음
  const toConfirm = (patch: Partial<Draft> = {}) => {
    setLinear(false);
    setView('confirm');
    const d = { ...draft, ...patch };
    if (d.kind && d.title.trim()) {
      const line = describe({ ...d, title: d.title.trim() }, today);
      AccessibilityInfo.announceForAccessibility(`${line}, ${mode === 'add' ? '등록할까요' : '이렇게 고칠까요'}?`);
    }
  };
  const next = (from: Step, patch: Partial<Draft> = {}) => {
    setError(null);
    const i = ORDER.indexOf(from);
    if (linear && i < ORDER.length - 1) setView(ORDER[i + 1]);
    else toConfirm(patch);
  };

  const submit = async () => {
    if (!fields) return;
    const key = JSON.stringify(fields);
    if (request.current?.key !== key) request.current = { key, id: newRequestId() };
    setBusy(true);
    setError(null);
    try {
      const result = await save(fields, request.current.id);
      if (result === 'unchanged') {
        setView('unchanged');
        AccessibilityInfo.announceForAccessibility(NOTHING_CHANGED);
        return;
      }
      setSaved(result);
      setView('done');
      AccessibilityInfo.announceForAccessibility(
        savedSpoken(fields, result.nextAt, result.reminder, today, mode === 'add' ? '등록해 두었어요' : '고쳐 두었어요'),
      );
    } catch (e) {
      if (e instanceof ApiError && e.code === 'DUPLICATE_TODO') {
        const id = e.detail.existing_todo_id;
        setError({ kind: 'duplicate', id: typeof id === 'string' ? id : null });
        AccessibilityInfo.announceForAccessibility(duplicateLine(fields.title));
      } else if (e instanceof ApiError && e.code === 'INVALID_DATE') {
        setError({ kind: 'past' });
        // 오늘 한 번짜리면 날짜가 아니라 시각이 지난 것이라 '몇 시'로 (날짜를 다시 골라도 같은 실패, #96 A 리뷰)
        setView(!fields.repeat && fields.date === today ? 'time' : 'when');
        AccessibilityInfo.announceForAccessibility(PAST_DATE);
      } else if (e instanceof ApiError && e.code === 'REPEAT_ENDED') {
        // 다시 눌러도 같은 실패라 "다시 눌러 주세요"가 아니라 새로 추가하게 (이름·종류만 바꾸면 아니요 → 이름·종류).
        // 거절된 날짜·시각·되풀이는 처음 값으로 되돌림. 남겨 두면 이름만 고쳐도 같이 보내져 또 409 (#105 A 리뷰)
        const { date, time, timeHint, repeat } = initial;
        update({ date, time, timeHint, repeat });
        setError({ kind: 'ended' });
        AccessibilityInfo.announceForAccessibility(`${REPEAT_ENDED}. ${SCHEDULE_RESTORED}`);
      } else {
        setError({ kind: 'failed' });
        AccessibilityInfo.announceForAccessibility(SAVE_FAILED);
      }
    } finally {
      setBusy(false);
    }
  };

  const banner = error?.kind === 'past' && <Txt variant="large">{PAST_DATE}</Txt>;

  switch (view) {
    case 'choose':
      return (
        <>
          <Txt variant="title">무엇을 고칠까요?</Txt>
          {fields && <Txt variant="large">{describe(fields, today)}</Txt>}
          <OptionButton label="이름·종류" onPress={() => setView('what')} />
          <OptionButton label={draft.repeat ? '시작하는 날' : '날짜'} onPress={() => setView('when')} />
          <OptionButton label="시각" onPress={() => setView('time')} />
          <OptionButton label="되풀이" onPress={() => setView('repeat')} />
          {mode === 'add' && <BigButton label="이대로 등록하기" disabled={!fields} onPress={() => toConfirm()} />}
        </>
      );
    case 'what':
      return <WhatStep draft={draft} update={update} onNext={(p) => next('what', p)} />;
    case 'when':
      return (
        <>
          {banner}
          <WhenStep draft={draft} today={today} update={update} onNext={(p) => next('when', p)} />
        </>
      );
    case 'time':
      return (
        <>
          {banner}
          <TimeStep draft={draft} update={update} onNext={(p) => next('time', p)} />
        </>
      );
    case 'repeat':
      return <RepeatStep draft={draft} update={update} onNext={(p) => next('repeat', p)} />;
    case 'confirm':
      return (
        <>
          <Txt variant="large">{mode === 'add' ? '이렇게 등록할까요?' : '이렇게 고칠까요?'}</Txt>
          {fields && <Txt variant="title">{describe(fields, today)}</Txt>}
          {fields && (
            // 저장 전에는 B가 폰으로 알림을 보낼 수 있는지 몰라서 알림을 약속하지 않고 시각만 (#96 A 리뷰)
            <Txt>{fields.time || fields.timeHint ? `시각: ${timeLabel(fields)}` : NO_ALERT}</Txt>
          )}
          {/* 409 REPEAT_ENDED 뒤에는 카드가 처음 일정으로 돌아가 있어서 네를 숨김. 누르면 "바뀐 것이 없어요"로 가서
              방금 들은 "새로 추가해 주세요"와 달라짐 (#105 A 리뷰) */}
          {error?.kind !== 'ended' && <BigButton label="네" disabled={busy || !fields} onPress={() => void submit()} />}
          <BigButton
            label="아니요"
            disabled={busy}
            onPress={() => {
              setError(null);
              setView('choose');
            }}
          />
          {error?.kind === 'failed' && <Txt>{SAVE_FAILED}</Txt>}
          {error?.kind === 'ended' && (
            <>
              <Txt variant="large">{REPEAT_ENDED}</Txt>
              <Txt>{SCHEDULE_RESTORED}</Txt>
              <LinkButton
                label="새로 추가하기"
                hint="이름·종류는 그대로 두고 날짜부터 새로 넣습니다"
                // 이름·종류는 넘겨서 다시 적지 않게 (#105 A 리뷰). 일정은 새로 고름
                onPress={() =>
                  router.replace({
                    pathname: '/senior/todos/new',
                    params: { title: draft.title.trim(), kind: draft.kind ?? '' },
                  })
                }
              />
            </>
          )}
          {error?.kind === 'duplicate' && fields && (
            <>
              <Txt variant="large">{duplicateLine(fields.title)}</Txt>
              {error.id && (
                <LinkButton
                  label="그 할 일 보기"
                  onPress={() => router.replace({ pathname: '/senior/todos/[id]', params: { id: error.id! } })}
                />
              )}
            </>
          )}
        </>
      );
    case 'done':
      return (
        <>
          <Txt variant="title">{mode === 'add' ? '✔ 등록해 두었어요' : '✔ 고쳐 두었어요'}</Txt>
          {fields && <Txt variant="large">{describe(fields, today)}</Txt>}
          {fields && <Txt>{alertLine(!!(fields.time || fields.timeHint), saved.nextAt, saved.reminder, today)}</Txt>}
          <BigButton label="오늘 할 일로" onPress={() => router.dismissTo('/senior/todos')} />
        </>
      );
    case 'unchanged':
      return (
        <>
          <Txt variant="title">{NOTHING_CHANGED}</Txt>
          {fields && <Txt variant="large">{describe(fields, today)}</Txt>}
          <BigButton label="돌아가기" onPress={() => router.back()} />
        </>
      );
  }
}

type StepProps = {
  draft: Draft;
  update: (p: Partial<Draft>) => void;
  /** 다음으로. patch는 방금 고른 값 (확인 화면에서 바로 읽으려고) */
  onNext: (patch?: Partial<Draft>) => void;
};

/** ① 무엇을: 이름 + 종류. 자판의 받아쓰기(🎤)로도 넣을 수 있음 */
function WhatStep({ draft, update, onNext }: StepProps) {
  return (
    <>
      <Txt variant="title">무엇을 하세요?</Txt>
      <TextInput
        value={draft.title}
        onChangeText={(title) => update({ title })}
        placeholder="예: 치과 예약"
        placeholderTextColor={Colors.textSecondary}
        accessibilityLabel="할 일 이름"
        maxFontSizeMultiplier={1.6}
        returnKeyType="done"
        style={styles.input}
      />
      <Txt variant="large">어떤 일인가요?</Txt>
      <View style={styles.row}>
        {(Object.keys(KIND_NAME) as TodoKind[]).map((k) => (
          <OptionButton key={k} label={KIND_NAME[k]} selected={draft.kind === k} onPress={() => update({ kind: k })} />
        ))}
      </View>
      <BigButton label="다음" disabled={!draft.kind || draft.title.trim() === ''} onPress={() => onNext()} />
    </>
  );
}

/** ② 언제: 오늘·내일·모레, 그 밖의 날은 하루씩 앞뒤로 (달력 대신 큰 버튼). 반복이면 "언제부터" */
function WhenStep({ draft, today, update, onNext }: StepProps & { today: string }) {
  const near = [0, 1, 2].map((n) => addDays(today, n));
  const [picking, setPicking] = useState(!near.includes(draft.date) && draft.date > today);
  const pick = (date: string) => {
    update({ date });
    onNext({ date });
  };
  const date = draft.date < today ? today : draft.date;

  return (
    <>
      <Txt variant="title">{draft.repeat ? '언제부터 하세요?' : '언제 하세요?'}</Txt>
      {!picking ? (
        <>
          {near.map((d) => (
            <OptionButton key={d} label={dateLabel(d, today)} selected={draft.date === d} onPress={() => pick(d)} />
          ))}
          <OptionButton
            label="다른 날 고르기"
            onPress={() => {
              update({ date: date > addDays(today, 2) ? date : addDays(today, 3) });
              setPicking(true);
            }}
          />
        </>
      ) : (
        <>
          <Txt variant="title">{fullDateLabel(date, today)}</Txt>
          <View style={styles.row}>
            {date > today && (
              <OptionButton
                label="◀ 하루 앞"
                hint="하루 앞 날짜로"
                onPress={() => update({ date: addDays(date, -1) })}
              />
            )}
            <OptionButton label="하루 뒤 ▶" hint="하루 뒤 날짜로" onPress={() => update({ date: addDays(date, 1) })} />
          </View>
          <View style={styles.row}>
            <OptionButton label="일주일 뒤 ▶▶" onPress={() => update({ date: addDays(date, 7) })} />
          </View>
          <BigButton label="이 날로" onPress={() => pick(date)} />
        </>
      )}
    </>
  );
}

/** ③ 몇 시: 때(아침·점심·저녁·주무시기 전)는 `time_hint`, 시각은 오전·오후 + 시·분 큰 버튼 (돌리는 선택기 안 씀) */
function TimeStep({ draft, update, onNext }: StepProps) {
  const [picking, setPicking] = useState(draft.time !== null);
  const initialHour = draft.time ? Number(draft.time.slice(0, 2)) : null;
  const [pm, setPm] = useState(initialHour !== null ? initialHour >= 12 : true);
  const [hour12, setHour12] = useState<number | null>(initialHour === null ? null : initialHour % 12 || 12);
  const [minute, setMinute] = useState(draft.time ? Number(draft.time.slice(3, 5)) : 0);

  const hour24 = hour12 === null ? null : pm ? (hour12 % 12) + 12 : hour12 % 12;
  const choose = (patch: Pick<Draft, 'time' | 'timeHint'>) => {
    update(patch);
    onNext(patch);
  };

  if (!picking) {
    return (
      <>
        <Txt variant="title">몇 시에 하세요?</Txt>
        {HINTS.map((h) => (
          <OptionButton
            key={h}
            label={HINT_NAME[h]}
            selected={draft.timeHint === h}
            onPress={() => choose({ time: null, timeHint: h })}
          />
        ))}
        <OptionButton label="시각 고르기" onPress={() => setPicking(true)} />
        <OptionButton
          label="정하지 않음"
          hint="알림 없이 둡니다"
          selected={draft.time === null && draft.timeHint === null}
          onPress={() => choose({ time: null, timeHint: null })}
        />
      </>
    );
  }

  return (
    <>
      <Txt variant="title">몇 시에 하세요?</Txt>
      <Txt variant="title">{hour24 === null ? '시를 골라 주세요' : timePhrase(hour24, minute)}</Txt>
      <View style={styles.row}>
        <OptionButton label="오전" selected={!pm} onPress={() => setPm(false)} />
        <OptionButton label="오후" selected={pm} onPress={() => setPm(true)} />
      </View>
      <Txt variant="large">시</Txt>
      <View style={styles.grid}>
        {Array.from({ length: 12 }, (_, i) => i + 1).map((h) => (
          <OptionButton
            key={h}
            label={`${h}`}
            spokenLabel={`${h}시`}
            selected={hour12 === h}
            onPress={() => setHour12(h)}
          />
        ))}
      </View>
      <Txt variant="large">분</Txt>
      <View style={styles.grid}>
        {MINUTES.map((m) => (
          <OptionButton
            key={m}
            label={m === 0 ? '정각' : `${m}`}
            spokenLabel={m === 0 ? '정각' : `${m}분`}
            selected={minute === m}
            onPress={() => setMinute(m)}
          />
        ))}
      </View>
      <BigButton
        label="이 시각으로"
        disabled={hour24 === null}
        onPress={() =>
          hour24 !== null &&
          choose({ time: `${String(hour24).padStart(2, '0')}:${String(minute).padStart(2, '0')}`, timeHint: null })
        }
      />
      <LinkButton label="아침·점심처럼 고르기" onPress={() => setPicking(false)} />
    </>
  );
}

/** ④ 반복: 한 번만 / 매일 / 매주 (요일 여러 개) */
function RepeatStep({ draft, update, onNext }: StepProps) {
  const [weekly, setWeekly] = useState(draft.repeat?.freq === 'weekly');
  const [days, setDays] = useState<string[]>(draft.repeat?.weekdays ?? []);
  const choose = (repeat: Repeat | null) => {
    update({ repeat });
    onNext({ repeat });
  };
  const toggle = (d: string) => setDays((ds) => (ds.includes(d) ? ds.filter((x) => x !== d) : [...ds, d]));

  if (!weekly) {
    return (
      <>
        <Txt variant="title">되풀이하세요?</Txt>
        <OptionButton label="한 번만" selected={draft.repeat === null} onPress={() => choose(null)} />
        <OptionButton
          label="매일"
          selected={draft.repeat?.freq === 'daily'}
          onPress={() => choose({ freq: 'daily' })}
        />
        <OptionButton label="매주 …" onPress={() => setWeekly(true)} />
      </>
    );
  }

  const ordered = WEEKDAYS.filter((d) => days.includes(d));
  return (
    <>
      <Txt variant="title">무슨 요일마다 하세요?</Txt>
      <Txt variant="large">
        {ordered.length
          ? repeatLabel({ freq: 'weekly', weekdays: ordered })
          : '요일을 골라 주세요 (여러 개 고를 수 있어요)'}
      </Txt>
      <View style={styles.grid}>
        {WEEKDAYS.map((d, i) => (
          <OptionButton
            key={d}
            label={WEEKDAY_NAME[i]}
            spokenLabel={`${WEEKDAY_NAME[i]}요일`}
            selected={days.includes(d)}
            onPress={() => toggle(d)}
          />
        ))}
      </View>
      <BigButton
        label="다 골랐어요"
        disabled={ordered.length === 0}
        onPress={() => choose({ freq: 'weekly', weekdays: ordered })}
      />
      <LinkButton label="매일·한 번만 고르기" onPress={() => setWeekly(false)} />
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
  row: { flexDirection: 'row', gap: Spacing.small, flexWrap: 'wrap' },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: Spacing.small },
});
