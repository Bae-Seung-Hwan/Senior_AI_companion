/**
 * Android 알림 채널 두 개 (b-stack.md 2장, 명세 4 `priority`).
 * B 서버가 Expo Push로 보낼 때 `channelId`에 이 ID를 넣습니다. 기기에 없는 채널로 보내면 알림이 안 보이므로
 * 앱을 켤 때마다 만들어 둡니다 (이미 있으면 그대로).
 *
 * Android는 채널을 만든 뒤 앱이 중요도를 바꿀 수 없어서, ID와 중요도를 바꾸려면 새 ID를 써야 합니다.
 */
import { AndroidImportance, setNotificationChannelAsync } from 'expo-notifications';
import { Platform } from 'react-native';

export const CHANNELS = {
  /** 긴급 알림(사기·응급) `priority: "urgent"`. 소리 + 화면 켜짐, 방해 금지 무시는 사용자가 허용했을 때만 */
  urgent: 'urgent',
  /** 하루 요약·할 일 알림 `priority: "normal"` */
  normal: 'normal',
} as const;

export async function ensureNotificationChannels(): Promise<void> {
  if (Platform.OS !== 'android') return; // iOS는 채널이 없음. time-sensitive는 app.json 설정으로
  await setNotificationChannelAsync(CHANNELS.urgent, {
    name: '긴급 알림',
    description: '사기 의심, 응급 상황처럼 바로 확인해야 하는 알림',
    importance: AndroidImportance.MAX,
    bypassDnd: true,
    enableVibrate: true,
    vibrationPattern: [0, 400, 200, 400],
  });
  await setNotificationChannelAsync(CHANNELS.normal, {
    name: '일반 알림',
    description: '할 일·복약 알림, 하루 요약',
    importance: AndroidImportance.DEFAULT,
  });
}
