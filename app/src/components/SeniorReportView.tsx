import { View } from 'react-native';

import type { SeniorReport } from '@/api/b';
import { BigButton } from '@/components/BigButton';
import { Txt } from '@/components/Txt';
import { reportSpeech, seniorSections } from '@/lib/seniorReport';
import { todayIn } from '@/lib/speech';
import { useReadAloud } from '@/lib/useReadAloud';

/**
 * R1 하루 요약 본문 (#30, 구성안 `docs/screens/senior-reports.md` R1).
 * 공유 범위와 상관없이 모든 칸을 보여 주고, 칸마다 보호자에게 갔는지를 글자로 적습니다.
 * 기분을 점수·색·얼굴로 보여 주지 않고 `mood_level`은 받지도 않습니다.
 */
export function SeniorReportView({ report }: { report: SeniorReport }) {
  const { reading, toggle } = useReadAloud();
  const today = todayIn();
  return (
    <>
      <BigButton
        label={reading ? '그만 읽기' : '🔊 읽어 주기'}
        hint="이 하루 요약을 소리로 읽어 드립니다"
        onPress={() => toggle(reportSpeech(report, today))}
      />
      <Txt variant="large">{report.brief}</Txt>
      {seniorSections(report).map((s) => (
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
