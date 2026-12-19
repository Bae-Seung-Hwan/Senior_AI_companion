import { useState } from 'react';
import { AccessibilityInfo, View } from 'react-native';

import { BigButton } from '@/components/BigButton';
import { Txt } from '@/components/Txt';
import { openDialer } from '@/lib/call';

type Props = {
  label: string;
  /** 걸 번호. 어르신 번호가 없으면 null → 버튼은 그대로, 누르면 안내 */
  number: string | null;
  hint?: string;
};

/**
 * 전화 버튼. 못 걸 때의 안내는 팝업 대신 버튼 바로 아래에 글로 띄웁니다
 * (웹에서도 보이고, 급할 때 닫기 버튼을 한 번 더 누르지 않아도 됨).
 */
export function CallButton({ label, number, hint }: Props) {
  const [notice, setNotice] = useState<string | null>(null);
  const [noticeFor, setNoticeFor] = useState(number);
  // 다시 불러와 번호가 생기거나 바뀌면 예전 안내("번호가 아직 등록되지 않았어요")는 지움 (React "props가 바뀔 때 state 맞추기")
  if (noticeFor !== number) {
    setNoticeFor(number);
    setNotice(null);
  }

  const onPress = async () => {
    const message = await openDialer(number);
    setNotice(message);
    if (message) AccessibilityInfo.announceForAccessibility(message);
  };

  return (
    <View style={{ gap: 8 }}>
      <BigButton label={label} hint={hint} icon="call" onPress={onPress} />
      {notice && <Txt>{notice}</Txt>}
    </View>
  );
}
