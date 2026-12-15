import { router } from 'expo-router';
import { View } from 'react-native';

import type { TodoAnswer, TodoCard, TodoResult } from '@/api/companion';
import { BigButton } from '@/components/BigButton';
import { Card } from '@/components/Card';
import { LinkButton } from '@/components/LinkButton';
import { Txt } from '@/components/Txt';
import { Spacing } from '@/constants/theme';
import { josa } from '@/lib/todoText';
import { cardLines, cardOutcome, STAGE_ANSWERS, STAGE_QUESTION, TODO_ANSWER_LABEL } from '@/lib/todoCard';

/**
 * 말로 등록 확인 카드 (T5). A가 소리로 묻는 것을 크게 다시 보여 주고 버튼으로도 대답하게 함
 * (귀가 어두운 분도 눈으로 확인하게). 버튼은 말로 대답한 것과 똑같이 A에 넘어감.
 * 대답할 때까지 저절로 사라지지 않음
 */
export function TodoConfirmCard({
  card,
  disabled,
  onAnswer,
}: {
  card: TodoCard;
  disabled: boolean;
  onAnswer: (answer: TodoAnswer) => void;
}) {
  return (
    <Card>
      <View accessibilityLiveRegion="polite" style={{ gap: Spacing.small }}>
        {card.more && <Txt variant="secondary">하나 더 있어요</Txt>}
        <Txt variant="large">{STAGE_QUESTION[card.stage]}</Txt>
        {cardLines(card).map((line, i) => (
          <Txt key={i} variant="title">
            {line}
          </Txt>
        ))}
      </View>
      <View style={{ gap: Spacing.medium, marginTop: Spacing.small }}>
        {STAGE_ANSWERS[card.stage].map((answer) => (
          <BigButton
            key={answer}
            label={TODO_ANSWER_LABEL[answer]}
            hint={card.stage === 'confirm' ? `${card.title}${josa(card.title, '을', '를')} 등록할지 대답합니다` : '알려 드릴 때를 고릅니다'}
            disabled={disabled}
            onPress={() => onAnswer(answer)}
          />
        ))}
      </View>
    </Card>
  );
}

/** 지나간 카드: 버튼 없이 결과 한 줄 (눌러도 아무 일 없는 버튼을 남기지 않음) */
export function TodoOutcomeCard({ card, result, today }: { card: TodoCard; result: TodoResult; today: string }) {
  const outcome = cardOutcome(card, result, today);
  if (!outcome) return null;
  const { link } = outcome;
  return (
    <Card>
      <Txt variant="large">{outcome.head}</Txt>
      {cardLines(card).map((line, i) => (
        <Txt key={i}>{line}</Txt>
      ))}
      {outcome.detail && <Txt variant="secondary">{outcome.detail}</Txt>}
      {link && (
        <LinkButton
          label={link.label}
          onPress={() =>
            link.todoId
              ? router.push({ pathname: '/senior/todos/[id]', params: { id: link.todoId } })
              : router.push('/senior')
          }
        />
      )}
    </Card>
  );
}
