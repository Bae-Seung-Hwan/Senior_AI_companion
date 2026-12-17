import { Api } from '@/api/config';
import { getJson, sendJson } from '@/api/http';

type Preferences = { report_receive_time: string | null };

export async function fetchReportTime(guardianId: string) {
  const data = await getJson<Preferences>(
    `${Api.report}/guardian/preferences?user_id=${encodeURIComponent(guardianId)}`,
  );
  return data.report_receive_time;
}

export async function saveReportTime(guardianId: string, time: string | null) {
  await sendJson<Preferences>('PUT', `${Api.report}/guardian/preferences`, {
    user_id: guardianId,
    report_receive_time: time,
  });
}
