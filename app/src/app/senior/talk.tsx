import { router } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useRef } from 'react';
import { Pressable, ScrollView, type ScrollViewInstance, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { DangerWarning } from '@/components/DangerWarning';
import { Icon, type IconName } from '@/components/Icon';
import { TodoConfirmCard, TodoOutcomeCard } from '@/components/TodoConfirmCard';
import { Txt } from '@/components/Txt';
import { Colors, FontSize, KeepAll, MicShadow, MinTouch, Radius, Spacing } from '@/constants/theme';
import { todayIn } from '@/lib/speech';
import { CALL_LABEL } from '@/lib/talk';
import { type Phase, useTalk } from '@/lib/useTalk';

/** 지금 무엇을 하는지 (마이크 위 파랑 글씨). 기다리는 동안 멈춘 것처럼 보이지 않게 */
const STATUS: Record<Phase, string> = {
  idle: '말하기를 누르고 말씀해 주세요',
  listening: '듣고 있어요…',
  thinking: '생각하고 있어요…',
  speaking: '말하고 있어요…',
};

/** 맨 아래에서 이만큼(px) 안이면 맨 아래를 보는 것으로 침 */
const NEAR_BOTTOM = 80;

/** 듣는 중 파형 막대 높이 (꾸밈) */
const WAVE = [14, 26, 40, 30, 52, 34, 44, 22, 30, 14];

/**
 * 말벗 대화 (#19·#20). 탭 바 없는 전체 화면: 위는 대화(오래된 말이 위, 방금 말이 아래), 아래 흰 판에 상태·큰 마이크·다시 듣기.
 * 듣기·보내기·읽기 흐름은 `useTalk`, 소리는 기기 STT·TTS (`src/voice/`).
 * 사기·응급 경고 중에는 화면 머리가 빨강으로 바뀌고 대화 맨 아래에 경고 카드(#27)가 나옴. 경고 중에 다른 말을 해도
 * 경고 말은 그대로 두고, 그 대답은 위 대화에 보임
 */
export default function SeniorTalk() {
  const t = useTalk(Api.demoSeniorId);
  const listening = t.phase === 'listening';
  const today = todayIn();
  const insets = useSafeAreaInsets();
  const scroll = useRef<ScrollViewInstance>(null);
  const atBottom = useRef(true);
  const shownTurns = useRef(0);
  const danger = !!t.warning;
  const close = () => (router.canGoBack() ? router.back() : router.replace('/senior'));

  return (
    <View style={styles.screen}>
      <StatusBar style={danger ? 'light' : 'dark'} />
      <View style={[styles.head, { paddingTop: insets.top + Spacing.small }, danger && styles.headDanger]}>
        <HeadButton icon="back" label="뒤로" danger={danger} onPress={close} />
        <Text accessibilityRole="header" style={[styles.headTitle, danger && styles.onDanger]} maxFontSizeMultiplier={1.6}>
          말벗과 이야기
        </Text>
        <HeadButton icon="close" label="닫기" danger={danger} onPress={close} />
      </View>

      <ScrollView
        ref={scroll}
        testID="chat"
        style={styles.chat}
        contentContainerStyle={styles.chatContent}
        // 새 대화 줄이 생기거나 이미 맨 아래 근처를 보고 있을 때만 맨 아래(방금 말)로. 위로 올려 지난 말을 읽는 중에는
        // 듣는 중 글자(partial)가 바뀌어도 튀지 않게
        onScroll={({ nativeEvent: { contentOffset, layoutMeasurement, contentSize } }) => {
          atBottom.current = contentOffset.y + layoutMeasurement.height >= contentSize.height - NEAR_BOTTOM;
        }}
        scrollEventThrottle={100}
        onContentSizeChange={() => {
          if (atBottom.current || t.turns.length !== shownTurns.current) scroll.current?.scrollToEnd({ animated: true });
          shownTurns.current = t.turns.length;
        }}
      >
        {t.turns.map((turn) =>
          // 경고 중에는 그 경고 말을 경고 카드 안에서 보여 주므로 말풍선으로 또 쌓지 않음
          danger && turn.id === t.warningTurnId ? null : turn.who === 'todo' ? (
            <TodoOutcomeCard key={turn.id} card={turn.card} result={turn.result} today={today} />
          ) : (
            <Bubble key={turn.id} mine={turn.who === 'senior'} text={turn.text} />
          ),
        )}
        {listening && t.partial !== '' && <Bubble mine text={t.partial} />}

        {/* 할 일 확인 카드 (T5). 경고 중에는 경고에 먼저 대답하시게 버튼을 막음 */}
        {t.todoCard && (
          <TodoConfirmCard
            card={t.todoCard}
            disabled={t.phase === 'thinking' || listening || danger}
            onAnswer={(a) => void t.answerCard(a)}
          />
        )}

        {t.warning && (
          <DangerWarning
            warning={t.warning}
            said={t.warningSaid}
            disabled={t.phase === 'thinking' || listening}
            onChoose={(c) => void t.choose(c)}
          />
        )}

        {t.notice && (
          <Card>
            <Txt variant="large">{t.notice}</Txt>
          </Card>
        )}
        {t.canResend && <BigButton label="다시 보내기" hint="방금 하신 말을 다시 보냅니다" onPress={() => void t.resend()} />}

        {t.call && !t.warning && (
          <BigButton
            label={CALL_LABEL[t.call]}
            hint="전화 앱을 엽니다. 통화 버튼을 누르시면 걸립니다"
            onPress={() => t.call && void t.placeCall(t.call)}
          />
        )}
      </ScrollView>

      <View style={[styles.sheet, { paddingBottom: insets.bottom + Spacing.large }]}>
        {listening && (
          <View style={styles.wave} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            {WAVE.map((h, i) => (
              <View key={i} style={[styles.waveBar, { height: h }]} />
            ))}
          </View>
        )}
        <Text style={styles.status} maxFontSizeMultiplier={1.6} accessibilityLiveRegion="polite">
          {danger && t.phase === 'idle' ? '말로 대답하셔도 돼요' : STATUS[t.phase]}
        </Text>
        <View style={styles.controls}>
          <View style={styles.side}>
            {t.canReplay && (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="다시 듣기"
                accessibilityHint="AI의 마지막 대답을 다시 읽어 드립니다"
                accessibilityState={{ disabled: t.phase !== 'idle' }}
                disabled={t.phase !== 'idle'}
                onPress={() => void t.replay()}
                style={({ pressed }) => [styles.replay, pressed && styles.pressed, t.phase !== 'idle' && styles.dim]}
              >
                <Icon name="replay" size={30} color={Colors.text} />
                <Text style={[styles.replayText, KeepAll]} maxFontSizeMultiplier={1.4}>다시 듣기</Text>
              </Pressable>
            )}
          </View>
          <View style={[styles.ring, listening && styles.ringOn]}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={listening ? '다 말했어요' : '말하기'}
              accessibilityHint={listening ? '들은 데까지 보냅니다' : '누르고 말씀하시면 AI가 듣고 대답합니다'}
              accessibilityState={{ disabled: t.phase === 'thinking' }}
              disabled={t.phase === 'thinking'}
              onPress={listening ? t.stopListening : () => void t.startListening()}
              style={({ pressed }) => [styles.mic, pressed && styles.pressed, t.phase === 'thinking' && styles.micOff]}
            >
              <Icon name={listening ? 'stop' : 'mic'} size={48} color={Colors.onPrimary} />
            </Pressable>
          </View>
          <View style={styles.side} />
        </View>
      </View>
    </View>
  );
}

function HeadButton({ icon, label, danger, onPress }: { icon: IconName; label: string; danger: boolean; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={({ pressed }) => [styles.headButton, pressed && styles.pressed]}
    >
      <Icon name={icon} size={34} color={danger ? Colors.onUrgent : Colors.text} />
    </Pressable>
  );
}

/** 말풍선: AI는 왼쪽 흰 바탕, 어르신 말은 오른쪽 파랑 바탕 */
function Bubble({ mine, text }: { mine: boolean; text: string }) {
  return (
    <View
      accessible
      accessibilityLabel={`${mine ? '나' : 'AI 말벗'}: ${text}`}
      style={[styles.bubble, mine ? styles.mine : styles.theirs]}
    >
      <Text style={[styles.bubbleText, mine && styles.onPrimary, KeepAll]} maxFontSizeMultiplier={2}>
        {text}
      </Text>
    </View>
  );
}

const MIC = 96;

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: Colors.background },
  head: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: Spacing.small,
    paddingBottom: Spacing.small,
    backgroundColor: Colors.background,
  },
  headDanger: { backgroundColor: Colors.urgent },
  headTitle: { flex: 1, textAlign: 'center', fontSize: FontSize.large, fontWeight: '800', color: Colors.text },
  onDanger: { color: Colors.onUrgent },
  headButton: { minWidth: MinTouch, minHeight: MinTouch, alignItems: 'center', justifyContent: 'center' },
  chat: { flex: 1 },
  chatContent: { padding: Spacing.large, gap: Spacing.medium },
  bubble: { maxWidth: '85%', borderRadius: Radius.bubble, paddingHorizontal: Spacing.large, paddingVertical: Spacing.medium },
  theirs: { alignSelf: 'flex-start', backgroundColor: Colors.card, borderBottomLeftRadius: 6 },
  mine: { alignSelf: 'flex-end', backgroundColor: Colors.primary, borderBottomRightRadius: 6 },
  bubbleText: { fontSize: FontSize.button, lineHeight: FontSize.button * 1.45, fontWeight: '600', color: Colors.text },
  onPrimary: { color: Colors.onPrimary },
  sheet: {
    backgroundColor: Colors.card,
    borderTopLeftRadius: Radius.sheet,
    borderTopRightRadius: Radius.sheet,
    paddingTop: Spacing.large,
    paddingHorizontal: Spacing.large,
    alignItems: 'center',
    gap: Spacing.small,
  },
  wave: { flexDirection: 'row', alignItems: 'center', gap: 8, height: 56 },
  waveBar: { width: 8, borderRadius: 4, backgroundColor: Colors.primary, opacity: 0.85 },
  status: { fontSize: FontSize.button, fontWeight: '800', color: Colors.primary, textAlign: 'center' },
  controls: { flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch' },
  side: { flex: 1, alignItems: 'stretch', paddingRight: Spacing.small },
  replay: {
    minHeight: MinTouch + 16,
    borderRadius: Radius.bubble,
    backgroundColor: Colors.soft,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 4,
    gap: 2,
  },
  replayText: { fontSize: FontSize.body, fontWeight: '700', color: Colors.text },
  ring: { padding: 12, borderRadius: (MIC + 24) / 2 },
  ringOn: { backgroundColor: Colors.primarySoft },
  mic: {
    width: MIC,
    height: MIC,
    borderRadius: MIC / 2,
    backgroundColor: Colors.primary,
    alignItems: 'center',
    justifyContent: 'center',
    ...MicShadow,
  },
  micOff: { backgroundColor: Colors.disabled },
  pressed: { opacity: 0.7 },
  dim: { opacity: 0.5 },
});
