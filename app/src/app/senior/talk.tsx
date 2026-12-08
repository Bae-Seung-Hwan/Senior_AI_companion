import { View } from 'react-native';

import { Api } from '@/api/config';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { DangerWarning } from '@/components/DangerWarning';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';
import { Spacing } from '@/constants/theme';
import { CALL_LABEL } from '@/lib/talk';
import { type Phase, useTalk } from '@/lib/useTalk';

/** 지금 무엇을 하는지 (버튼 위 큰 글씨). 기다리는 동안 멈춘 것처럼 보이지 않게 */
const STATUS: Record<Phase, string> = {
  idle: '말하기를 누르고 말씀해 주세요',
  listening: '듣고 있어요…',
  thinking: '생각하고 있어요…',
  speaking: '말하고 있어요…',
};

/**
 * 말벗 대화 (#19·#20). 버튼 하나로 말하고, AI 답을 소리로 듣고 글자로도 봅니다.
 * 듣기·보내기·읽기 흐름은 `useTalk`, 소리는 기기 STT·TTS (`src/voice/`).
 * 사기·응급 경고 중에는 맨 위가 경고 화면(#27)으로 바뀌고, 지난 대화는 숨겨 버튼에만 눈이 가게 함
 */
export default function SeniorTalk() {
  const t = useTalk(Api.demoSeniorId);
  const listening = t.phase === 'listening';
  const lastAi = [...t.turns].reverse().find((turn) => turn.who === 'ai')?.text ?? null;

  return (
    <Screen>
      {t.warning && (
        <DangerWarning
          warning={t.warning}
          said={lastAi}
          disabled={t.phase === 'thinking' || listening}
          onChoose={(c) => void t.choose(c)}
        />
      )}

      <Txt variant={t.warning ? 'large' : 'title'}>
        {t.warning && t.phase === 'idle' ? '말로 대답하셔도 돼요' : STATUS[t.phase]}
      </Txt>

      {listening ? (
        <BigButton label="다 말했어요" hint="들은 데까지 보냅니다" onPress={t.stopListening} />
      ) : (
        <BigButton
          label="말하기"
          hint="누르고 말씀하시면 AI가 듣고 대답합니다"
          disabled={t.phase === 'thinking'}
          onPress={() => void t.startListening()}
        />
      )}

      {listening && t.partial !== '' && <Txt variant="large">{t.partial}</Txt>}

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

      {t.canReplay && (
        <BigButton
          label="다시 듣기"
          hint="AI의 마지막 대답을 다시 읽어 드립니다"
          disabled={t.phase !== 'idle'}
          onPress={() => void t.replay()}
        />
      )}

      {/* 대화 내용. 최근 말이 위로 (버튼 바로 아래에서 방금 답을 읽을 수 있게). 경고 중에는 숨김 */}
      {!t.warning && (
        <View style={{ gap: Spacing.medium, marginTop: Spacing.small }}>
          {[...t.turns].reverse().map((turn) => (
            <Card key={turn.id}>
              <Txt variant="secondary">{turn.who === 'senior' ? '나' : 'AI 말벗'}</Txt>
              <Txt variant="large">{turn.text}</Txt>
            </Card>
          ))}
        </View>
      )}
    </Screen>
  );
}
