import Constants, { ExecutionEnvironment } from 'expo-constants';
import { router, useRootNavigationState } from 'expo-router';
import * as Notifications from 'expo-notifications';
import { IosAuthorizationStatus } from 'expo-notifications';
import { useEffect } from 'react';
import { Platform } from 'react-native';

import { Api } from '@/api/config';
import { sendJson } from '@/api/http';
import { ensureNotificationChannels } from '@/notifications/channels';

export function guardianPushAvailable(): boolean {
  return !!Api.push && (Platform.OS === 'ios' || Platform.OS === 'android') &&
    Constants.executionEnvironment !== ExecutionEnvironment.StoreClient;
}

export async function enableGuardianPush(userId: string): Promise<'registered' | 'denied' | 'unavailable'> {
  const { push } = Api;
  const platform = Platform.OS;
  if (!push || !guardianPushAvailable()) return 'unavailable';
  const projectId = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId ??
    process.env.EXPO_PUBLIC_EAS_PROJECT_ID;
  if (typeof projectId !== 'string' || !projectId) return 'unavailable';

  await ensureNotificationChannels();
  const current = await Notifications.getPermissionsAsync();
  const permission = current.granted || !current.canAskAgain ? current : await Notifications.requestPermissionsAsync();
  if (!permission.granted && permission.ios?.status !== IosAuthorizationStatus.PROVISIONAL) return 'denied';

  const { data: token } = await Notifications.getExpoPushTokenAsync({ projectId });
  await sendJson('PUT', `${push.replace(/\/$/, '')}/guardian/push-token`, { user_id: userId, platform, token });
  return 'registered';
}

const isAlertId = (value: unknown): value is string => typeof value === 'string' && /^al_[1-9][0-9]*$/.test(value);
const isReportId = (value: unknown): value is string => typeof value === 'string' && /^r_[1-9][0-9]*$/.test(value);

export function guardianPushHref(data: Record<string, unknown> | undefined) {
  if (!data) return null;
  if (data.type === 'guardian_alert' && isAlertId(data.alert_id)) {
    return { pathname: '/guardian/alerts/[id]', params: { id: data.alert_id } } as const;
  }
  if (data.type === 'guardian_report') {
    if (isReportId(data.report_id)) return { pathname: '/guardian/reports/[id]', params: { id: data.report_id } } as const;
    if (typeof data.week_ending === 'string') return '/guardian' as const;
  }
  return null;
}

export function useGuardianPushNavigation() {
  const ready = !!useRootNavigationState()?.key;
  useEffect(() => {
    if (!ready || !guardianPushAvailable()) return;

    Notifications.setNotificationHandler({
      handleNotification: async () => ({
        shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false,
      }),
    });
    let handledId: string | undefined;
    function open(response: Notifications.NotificationResponse | null) {
      if (response?.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;
      const { identifier, content } = response.notification.request;
      if (identifier === handledId) return;
      const href = guardianPushHref(content.data);
      if (!href) return;
      handledId = identifier;
      router.push(href);
      Notifications.clearLastNotificationResponse();
    }

    const subscription = Notifications.addNotificationResponseReceivedListener(open);
    open(Notifications.getLastNotificationResponse());
    return () => {
      subscription.remove();
      Notifications.setNotificationHandler(null);
    };
  }, [ready]);
}
