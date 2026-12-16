import { fireEvent, waitFor } from '@testing-library/react-native';
import { renderRouter, screen, testRouter } from 'expo-router/testing-library';

import * as api from '@/api/b';
import GuardianAlertScreen from '@/app/guardian/alerts/[id]';
import GuardianAlertsScreen from '@/app/guardian/alerts/index';
import GuardianHome from '@/app/guardian/index';
import GuardianReportScreen from '@/app/guardian/reports/[id]';
import GuardianReportsScreen from '@/app/guardian/reports/index';

jest.mock('@/api/b');
const b = jest.mocked(api);

const routes = {
  'guardian/index': GuardianHome,
  'guardian/reports/index': GuardianReportsScreen,
  'guardian/reports/[id]': GuardianReportScreen,
  'guardian/alerts/index': GuardianAlertsScreen,
  'guardian/alerts/[id]': GuardianAlertScreen,
};

const latest = { reportId: 'r_2', date: '2026-11-22', brief: '최근에 이야기를 나누셨어요.', openedAt: null };
const older = { reportId: 'r_1', date: '2026-11-19', brief: '지난주 이야기를 나누셨어요.', openedAt: '2026-11-20' };
const alert: api.GuardianAlert = {
  alertId: 'al_1',
  type: 'fraud',
  severity: 'high',
  userResponse: 'dismissed',
  detectedAt: '2026-11-20T14:05:00+09:00',
  receivedAt: '2026-11-20T14:07:00+09:00',
  openedAt: '2026-11-20T15:00:00+09:00',
};

beforeEach(() => {
  jest.resetAllMocks();
  b.fetchGuardianSenior.mockResolvedValue({ seniorId: 'u_123', seniorName: '김영자 님', phone: null });
  b.fetchGuardianReports.mockResolvedValue([latest, older]);
  b.fetchAlerts.mockResolvedValue([alert]);
  b.fetchGuardianReport.mockResolvedValue({
    ...latest, sections: { schedule: '치과에 다녀오셨어요.' }, completedTodos: null, moodLevel: null,
  });
  b.fetchGuardianAlert.mockResolvedValue({
    ...alert, reason: '사칭 연락이 의심돼요.', category: null, stage: null, detectedAt: null,
    evidenceText: '비공개 근거 발화', emergencyAlertConsent: false, phone: null,
  });
  b.markReportOpened.mockImplementation(async () => {
    b.fetchGuardianReports.mockResolvedValue([{ ...latest, openedAt: '2026-11-23' }, older]);
  });
  b.markAlertOpened.mockResolvedValue();
});

it('홈 → 지난 요약 → 요약 상세 → 목록으로 돌아오면 읽음 표시가 갱신됨', async () => {
  const { getPathname } = await renderRouter(routes, { initialUrl: '/guardian' });
  await screen.findByText(latest.brief);
  expect(screen.queryByText(older.brief)).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: '지난 요약' }));
  expect(getPathname()).toBe('/guardian/reports');

  const unread = await screen.findByRole('button', { name: /안 읽은 요약.*최근에 이야기를/ });
  expect(screen.getByRole('button', { name: /지난주 이야기를/ })).toBeTruthy();
  expect(screen.queryByText('치과에 다녀오셨어요.')).toBeNull();
  expect(b.fetchGuardianReport).not.toHaveBeenCalled();
  expect(b.markReportOpened).not.toHaveBeenCalled();

  await fireEvent.press(unread);
  expect(getPathname()).toBe('/guardian/reports/r_2');
  await screen.findByText('치과에 다녀오셨어요.');
  expect(b.markReportOpened).toHaveBeenCalledWith('u_789', 'r_2');

  await testRouter.back();
  await waitFor(() => expect(screen.queryByRole('button', { name: /안 읽은 요약/ })).toBeNull());
  expect(screen.getByRole('button', { name: /최근에 이야기를/ })).toBeTruthy();
});

it('홈 → 긴급 알림 기록에서 지난 알림의 감지 시각과 반응을 보고 상세로 이동', async () => {
  const { getPathname } = await renderRouter(routes, { initialUrl: '/guardian' });
  expect(await screen.findByRole('button', { name: '긴급 알림 기록' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: '긴급 알림 기록' }));
  expect(getPathname()).toBe('/guardian/alerts');

  const row = await screen.findByRole('button', { name: /높은 긴급도, 사기 의심.*오후 2시 5분.*확인은 필요 없다고 하셨어요/ });
  expect(b.fetchGuardianAlert).not.toHaveBeenCalled();
  expect(b.markAlertOpened).not.toHaveBeenCalled();

  await fireEvent.press(row);
  expect(getPathname()).toBe('/guardian/alerts/al_1');
  expect(await screen.findByText('사칭 연락이 의심돼요.')).toBeTruthy();
});

it.each([
  ['/guardian/reports', b.fetchGuardianReports, '아직 받은 하루 요약이 없어요'],
  ['/guardian/alerts', b.fetchAlerts, '아직 받은 긴급 알림이 없어요'],
] as const)('%s에서 조회 실패 후 재시도하여 빈 목록을 표시', async (initialUrl, fetchList, emptyText) => {
  let rejectLoad!: (error: Error) => void;
  const pending = new Promise<never>((_resolve, reject) => {
    rejectLoad = reject;
  });
  fetchList.mockReturnValueOnce(pending).mockResolvedValueOnce([]);
  await renderRouter(routes, { initialUrl });
  expect(await screen.findByRole('button', { name: '어르신께 전화' })).toBeTruthy();
  rejectLoad(new Error('offline'));
  const retry = await screen.findByRole('button', { name: '다시 불러오기' });
  expect(screen.getByRole('button', { name: '어르신께 전화' })).toBeTruthy();
  await fireEvent.press(retry);
  expect(await screen.findByText(emptyText)).toBeTruthy();
  expect(fetchList).toHaveBeenCalledTimes(2);
});

it('감지 시각이 없는 알림은 목록에 수신 시각을 표시하지 않음', async () => {
  b.fetchAlerts.mockResolvedValue([{ ...alert, detectedAt: undefined }]);
  await renderRouter(routes, { initialUrl: '/guardian/alerts' });
  expect(await screen.findByRole('button', {
    name: '높은 긴급도, 사기 의심, 확인은 필요 없다고 하셨어요',
  })).toBeTruthy();
});
