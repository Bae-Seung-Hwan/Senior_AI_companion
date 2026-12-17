import { router } from 'expo-router';

import { BigButton } from '@/components/BigButton';
import { Screen } from '@/components/Screen';
import { Txt } from '@/components/Txt';

/**
 * 임시 첫 화면. 로그인(#40)이 생기면 가입할 때 고른 역할(`users.role`)로 바로 들어가고 이 화면은 없앱니다.
 */
export default function RolePicker() {
  return (
    <Screen>
      <Txt variant="title">누가 쓰시나요?</Txt>
      <Txt variant="secondary">시연용 화면입니다. 로그인이 생기면 없어집니다.</Txt>
      <BigButton label="어르신 · 가입하기" hint="성함과 사는 동네를 적어 가입합니다" onPress={() => router.push('/senior/signup')} />
      <BigButton label="어르신" hint="오늘 할 일 화면으로 갑니다" onPress={() => router.push('/senior')} />
      <BigButton label="어르신 · 말벗과 이야기" hint="말로 이야기하는 화면으로 갑니다" onPress={() => router.push('/senior/talk')} />
      <BigButton label="어르신 · 오늘의 추천" hint="오늘 해 볼 만한 활동을 봅니다" onPress={() => router.push('/senior/recommendations')} />
      <BigButton label="어르신 · 오늘 하루 요약" hint="AI가 쓴 하루 요약을 봅니다" onPress={() => router.push('/senior/reports')} />
      <BigButton label="초대받은 보호자" hint="초대 코드를 적어 어르신과 연결합니다" onPress={() => router.push('/guardian/accept')} />
      <BigButton label="보호자" hint="보호자 홈 화면으로 갑니다" onPress={() => router.push('/guardian')} />
    </Screen>
  );
}
