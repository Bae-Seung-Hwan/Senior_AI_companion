import { useState } from 'react';
import { View } from 'react-native';

import { BigButton } from '@/components/BigButton';
import { Txt } from '@/components/Txt';
import { enableGuardianPush, guardianPushAvailable } from '@/notifications/guardianPush';

export function GuardianPushRegistration({ userId }: { userId: string }) {
  const [registering, setRegistering] = useState(false);
  const [message, setMessage] = useState('');

  if (!guardianPushAvailable()) return null;

  async function register() {
    if (registering) return;
    setRegistering(true);
    setMessage('');
    try {
      const status = await enableGuardianPush(userId);
      setMessage({
        registered: '이 휴대폰으로 보호자 알림을 받아요.',
        denied: '휴대폰 설정에서 이 앱의 알림을 허용해 주세요.',
        unavailable: '이 빌드에서 푸시 설정을 찾지 못했어요.',
      }[status]);
    } catch {
      setMessage('알림을 등록하지 못했어요. 잠시 뒤 다시 눌러 주세요.');
    } finally {
      setRegistering(false);
    }
  }

  return (
    <>
      <BigButton label={registering ? '알림 등록 중이에요' : '이 휴대폰에서 보호자 알림 받기'}
        disabled={registering} onPress={register} />
      <View accessibilityLiveRegion="polite">{!!message && <Txt>{message}</Txt>}</View>
    </>
  );
}
