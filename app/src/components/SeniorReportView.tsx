import { View } from 'react-native';

import type { SeniorReport } from '@/api/b';
import { BigButton } from '@/components/BigButton';
import { Txt } from '@/components/Txt';
import { reportSpeech, SHARE_CHECKING, SHARE_UNKNOWN, seniorSections } from '@/lib/seniorReport';
import { todayIn } from '@/lib/speech';
import { useReadAloud } from '@/lib/useReadAloud';

/**
 * R1 하루 요약 본문 (#30, 구성안 `docs/screens/senior-reports.md` R1).
 * 공유 범위와 상관없이 모든 칸을 보여 주고, 칸마다 보호자에게 갔는지를 글자로 적습니다.
 * 기분을 점수·색·얼굴로 보여 주지 않고 `mood_level`은 받지도 않습니다.
 *
 * `onRetry`가 있으면 다시 불러오기가 실패해 보이는 공유 상태가 예전 값일 수 있다는 뜻입니다. 본문은 그대로 두고,
 * 공유 표시는 빼고 "확인하지 못했어요" + 다시 불러오기를 보여 줍니다 (#120 B 리뷰).
 * `checking`이면 화면에 돌아와 다시 받는 중이라, 받을 때까지 공유 표시를 빼고 "확인하고 있어요"만 보여 주고 읽습니다
 * (예전 공유 상태를 지금처럼 읽지 않게, #120 B 재리뷰).
 */
export function SeniorReportView({
  report,
  onRetry,
  checking = false,
}: {
  report: SeniorReport;
  onRetry?: () => void;
  checking?: boolean;
}) {
  const shareNote = onRetry ? SHARE_UNKNOWN : checking ? SHARE_CHECKING : null;
  const { reading, toggle } = useReadAloud();
  const today = todayIn();
  return (
    <>
      <BigButton
        label={reading ? '그만 읽기' : '🔊 읽어 주기'}
        hint="이 하루 요약을 소리로 읽어 드립니다"
        onPress={() => toggle(reportSpeech(report, today, shareNote))}
      />
      {onRetry ? (
        <View style={{ gap: 16 }}>
          <Txt>{SHARE_UNKNOWN}</Txt>
          <BigButton label="다시 불러오기" onPress={onRetry} />
        </View>
      ) : (
        checking && <Txt variant="secondary">{SHARE_CHECKING}</Txt>
      )}
      <Txt variant="large">{report.brief}</Txt>
      {seniorSections(shareNote ? { ...report, shared: null } : report).map((s) => (
        <View key={s.key} style={{ gap: 4 }}>
          <Txt variant="secondary">{s.title}</Txt>
          {s.lines.map((line, i) => (
            <Txt key={i}>{line}</Txt>
          ))}
          {s.share && <Txt variant="secondary">{s.share}</Txt>}
        </View>
      ))}
    </>
  );
}
