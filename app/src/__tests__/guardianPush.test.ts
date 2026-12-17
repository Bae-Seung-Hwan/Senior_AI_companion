import { guardianPushHref } from '@/notifications/guardianPush';

test('opens the guardian screen indicated by a push payload', () => {
  expect(guardianPushHref({ type: 'guardian_alert', alert_id: 'al_2' })).toEqual({
    pathname: '/guardian/alerts/[id]', params: { id: 'al_2' },
  });
  expect(guardianPushHref({ type: 'guardian_report', report_id: 'r_3' })).toEqual({
    pathname: '/guardian/reports/[id]', params: { id: 'r_3' },
  });
  expect(guardianPushHref({ type: 'guardian_report', week_ending: '2026-12-13' })).toBe('/guardian');
});

test('ignores unsupported types and invalid IDs', () => {
  expect(guardianPushHref(undefined)).toBeNull();
  expect(guardianPushHref({ type: 'guardian_alert', alert_id: 'https://example.com' })).toBeNull();
  expect(guardianPushHref({ type: 'guardian_report', report_id: 'r_0' })).toBeNull();
  expect(guardianPushHref({ type: 'todo_reminder' })).toBeNull();
});
