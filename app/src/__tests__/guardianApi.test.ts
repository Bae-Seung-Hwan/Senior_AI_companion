import {
  fetchAlerts,
  fetchGuardianAlert,
  fetchGuardianReport,
  fetchGuardianReports,
  fetchGuardianSenior,
  fetchGuardianSeniors,
  markAlertOpened,
  markReportOpened,
} from '@/api/b';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function respond(status: number, body: unknown) {
  const fn = jest.fn().mockResolvedValue({ ok: status < 400, status, json: async () => body });
  globalThis.fetch = fn;
  return fn;
}

const mockAlert = {
  alert_id: 'al_001',
  senior_id: 'u_123',
  senior_name: '김영자 님',
  type: 'emergency',
  category: null,
  stage: null,
  reason: '넘어지셨다고 하심',
  evidence: { text: '아까 넘어졌어', conversation_id: 'c_1', message_id: 'm_1' },
  detected_at: '2026-11-27T14:05:12+09:00',
  requested_severity: 'medium',
  severity: 'high',
  user_response: 'no_response',
  deliveries: [],
  received_at: '2026-11-27T14:05:13+09:00',
  responded_at: '2026-11-27T14:05:43+09:00',
  opened_at: null,
  emergency_alert_consent: true,
  phone: '+821011112222',
};

describe('fetchGuardianSeniors (B GET /guardian/seniors)', () => {
  const body = {
    seniors: [
      { senior_id: 'u_123', senior_name: '김영자 님', phone: '+821098765432' },
      { senior_id: 'u_456', senior_name: '박정호 님', phone: null },
    ],
  };

  it('보호자 user_id로 연결된 어르신 호칭·번호를, 화면에 쓰는 모양으로', async () => {
    const fetch = respond(200, body);
    expect(await fetchGuardianSeniors('u_789')).toEqual([
      { seniorId: 'u_123', seniorName: '김영자 님', phone: '+821098765432' },
      { seniorId: 'u_456', seniorName: '박정호 님', phone: null },
    ]);
    expect(fetch.mock.calls[0][0]).toBe('http://127.0.0.1:8042/guardian/seniors?user_id=u_789');
  });

  it('fetchGuardianSenior: 그 어르신만, 연결이 없으면 null', async () => {
    respond(200, body);
    expect((await fetchGuardianSenior('u_789', 'u_456'))?.seniorName).toBe('박정호 님');
    expect(await fetchGuardianSenior('u_789', 'u_999')).toBeNull();
  });
});

describe('fetchAlerts (B GET /guardian/seniors/{id}/alerts)', () => {
  it('보호자 user_id로 그 어르신의 알림을, 화면에 쓰는 모양으로', async () => {
    const fetchMock = respond(200, {
      alerts: [{ alert_id: 'al_002', senior_id: 'u_123', type: 'fraud', severity: 'medium', user_response: 'pending',
        detected_at: '2026-11-27T15:00:00+09:00', received_at: '2026-11-27T15:00:01+09:00', opened_at: null }],
    });
    await expect(fetchAlerts('u_789', 'u_123')).resolves.toEqual([
      { alertId: 'al_002', type: 'fraud', severity: 'medium', userResponse: 'pending',
        detectedAt: '2026-11-27T15:00:00+09:00', receivedAt: '2026-11-27T15:00:01+09:00', openedAt: null },
    ]);
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8049/guardian/seniors/u_123/alerts?user_id=u_789');
  });
});

describe('markAlertOpened (B POST /guardian/alerts/{id}/opened)', () => {
  it('보호자 user_id를 본문에 담아 POST, 오류는 그대로', async () => {
    const fetchMock = respond(200, { alert_id: 'al_001', opened_at: '2026-11-27T14:10:00+09:00' });
    await expect(markAlertOpened('u_789', 'al_001')).resolves.toBeUndefined();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('http://127.0.0.1:8049/guardian/alerts/al_001/opened');
    expect(init).toMatchObject({ method: 'POST' });
    expect(JSON.parse(init.body)).toEqual({ user_id: 'u_789' });
    respond(404, { error: { code: 'NOT_FOUND', message: '없는 alert_id입니다' } });
    await expect(markAlertOpened('u_789', 'al_999')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' });
  });
});

describe('fetchGuardianAlert (B GET /guardian/alerts/{id})', () => {
  it('화면에 쓰는 모양으로. 긴급 알림 동의·어르신 번호도', async () => {
    const fetchMock = respond(200, mockAlert);
    await expect(fetchGuardianAlert('u_789', 'al_001')).resolves.toEqual({
      alertId: 'al_001',
      type: 'emergency',
      severity: 'high',
      userResponse: 'no_response',
      receivedAt: '2026-11-27T14:05:13+09:00',
      reason: '넘어지셨다고 하심',
      category: null,
      stage: null,
      detectedAt: '2026-11-27T14:05:12+09:00',
      evidenceText: '아까 넘어졌어',
      emergencyAlertConsent: true,
      phone: '+821011112222',
      openedAt: null,
    });
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8049/guardian/alerts/al_001?user_id=u_789');
  });

  it('동의 칸이 없는 옛 응답이면 null (근거 발화를 보이지 않음)', async () => {
    const { emergency_alert_consent: _, ...old } = mockAlert;
    respond(200, old);
    await expect(fetchGuardianAlert('u_789', 'al_001')).resolves.toMatchObject({ emergencyAlertConsent: null });
  });

  it('없는 알림(404)은 null, 다른 오류는 그대로', async () => {
    respond(404, { error: { code: 'NOT_FOUND', message: '없는 alert_id입니다' } });
    await expect(fetchGuardianAlert('u_789', 'al_999')).resolves.toBeNull();
    respond(404, { error: { code: 'ROUTE_NOT_FOUND', message: '없는 경로입니다' } }); // 경로가 없는 서버 (mock·B 같음)
    await expect(fetchGuardianAlert('u_789', 'al_001')).rejects.toMatchObject({ status: 404 });
    respond(500, { error: { code: 'MOCK_FAILURE', message: 'x' } });
    await expect(fetchGuardianAlert('u_789', 'al_001')).rejects.toMatchObject({ status: 500 });
  });
});

describe('fetchGuardianReports (B GET /guardian/seniors/{id}/reports)', () => {
  it('보호자 user_id로 받은 요약을, 화면에 쓰는 모양으로', async () => {
    const fetchMock = respond(200, {
      reports: [{ report_id: 'r_2', date: '2026-11-22', brief: 'AI와 여섯 번 이야기를 나누셨어요.', opened_at: null }],
    });
    await expect(fetchGuardianReports('u_789', 'u_123')).resolves.toEqual([
      { reportId: 'r_2', date: '2026-11-22', brief: 'AI와 여섯 번 이야기를 나누셨어요.', openedAt: null },
    ]);
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8048/guardian/seniors/u_123/reports?user_id=u_789');
  });
});

describe('fetchGuardianReport (B GET /guardian/reports/{id})', () => {
  const detail = (over = {}) => ({
    report_id: 'r_1', senior_id: 'u_123', senior_name: '김영자 님', date: '2026-11-22',
    brief: 'AI와 여섯 번 이야기를 나누셨어요.', sections: {}, stats: { conversation_count: 6 }, mood_level: null,
    opened_at: null, ...over,
  });

  it('공유한 항목만: 일정을 안 켜면 끝낸 할 일 수도, 기분을 안 켜면 mood_level도 없음', async () => {
    const fetchMock = respond(200, detail({ sections: { schedule: '치과' }, stats: { conversation_count: 6, completed_todos: 2 },
      mood_level: 'good' }));
    await expect(fetchGuardianReport('u_789', 'r_1')).resolves.toEqual({
      reportId: 'r_1', date: '2026-11-22', brief: 'AI와 여섯 번 이야기를 나누셨어요.', openedAt: null,
      sections: { schedule: '치과' }, completedTodos: 2, moodLevel: 'good',
    });
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8048/guardian/reports/r_1?user_id=u_789');
    respond(200, detail());
    await expect(fetchGuardianReport('u_789', 'r_1')).resolves.toMatchObject({
      sections: {}, completedTodos: null, moodLevel: null,
    });
  });

  it('없거나 아직 안 받은 요약(404 NOT_FOUND)은 null, 경로가 없는 404와 다른 오류는 그대로', async () => {
    respond(404, { error: { code: 'NOT_FOUND', message: '없는 report_id입니다' } });
    await expect(fetchGuardianReport('u_789', 'r_9')).resolves.toBeNull();
    respond(404, { error: { code: 'ROUTE_NOT_FOUND', message: '없는 경로입니다' } });
    await expect(fetchGuardianReport('u_789', 'r_1')).rejects.toMatchObject({ status: 404 });
    respond(500, { error: { code: 'MOCK_FAILURE', message: 'x' } });
    await expect(fetchGuardianReport('u_789', 'r_1')).rejects.toMatchObject({ status: 500 });
  });
});

describe('markReportOpened (B POST /guardian/reports/{id}/opened)', () => {
  it('보호자 user_id를 본문에 담아 POST', async () => {
    const fetchMock = respond(200, { report_id: 'r_1', opened_at: '2026-11-22T21:10:00+09:00' });
    await expect(markReportOpened('u_789', 'r_1')).resolves.toBeUndefined();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('http://127.0.0.1:8048/guardian/reports/r_1/opened');
    expect(JSON.parse(init.body)).toEqual({ user_id: 'u_789' });
  });
});
