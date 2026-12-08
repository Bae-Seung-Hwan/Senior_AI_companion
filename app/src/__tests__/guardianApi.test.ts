import { fetchGuardianAlert, fetchGuardianReport, fetchGuardianReports, markAlertOpened } from '@/api/b';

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
  user_id: 'u_123',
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
  phone: null,
};

describe('markAlertOpened (mock POST /alerts/{id}/opened)', () => {
  it('본문 없이 POST, 오류는 그대로', async () => {
    const fetchMock = respond(200, { alert_id: 'al_001', deliveries: [], opened_at: '2026-11-27T14:10:00+09:00' });
    await expect(markAlertOpened('al_001')).resolves.toBeUndefined();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('http://127.0.0.1:8049/alerts/al_001/opened');
    expect(init).toMatchObject({ method: 'POST', body: undefined });
    respond(404, { error: { code: 'NOT_FOUND', message: '없는 alert_id입니다' } });
    await expect(markAlertOpened('al_999')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' });
  });
});

describe('fetchGuardianAlert (mock GET /alerts/{id})', () => {
  it('화면에 쓰는 모양으로. 긴급 알림 동의는 아직 모름(null) → 근거 발화 숨김', async () => {
    const fetchMock = respond(200, mockAlert);
    await expect(fetchGuardianAlert('al_001')).resolves.toEqual({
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
      emergencyAlertConsent: null,
      phone: null,
    });
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8049/alerts/al_001');
  });

  it('없는 알림(404)은 null, 다른 오류는 그대로', async () => {
    respond(404, { error: { code: 'NOT_FOUND', message: '없는 alert_id입니다' } });
    await expect(fetchGuardianAlert('al_999')).resolves.toBeNull();
    respond(404, { error: { code: 'HTTP_ERROR', message: '없는 경로' } }); // 경로가 없는 예전 mock
    await expect(fetchGuardianAlert('al_001')).rejects.toMatchObject({ status: 404 });
    respond(500, { error: { code: 'MOCK_FAILURE', message: 'x' } });
    await expect(fetchGuardianAlert('al_001')).rejects.toMatchObject({ status: 500 });
  });
});

describe('fetchGuardianReport (mock guardian_view)', () => {
  const view = (id: string, over = {}, sentAt: string | null = '2026-11-22T21:00:00+09:00') => ({
    sent_at: sentAt,
    guardian_view: { report_id: id, date: '2026-11-22', brief: 'AI와 여섯 번 이야기를 나누셨어요.', sections: {}, stats: {}, ...over },
  });

  it('공유한 항목만: 일정을 안 켜면 끝낸 할 일 수도, 기분을 안 켜면 mood_level도 없음', async () => {
    respond(200, {
      reports: [
        view('r_001', { sections: { schedule: '치과' }, stats: { conversation_count: 6, completed_todos: 2 }, mood_level: 'good' }),
        view('r_002', { stats: { conversation_count: 1 } }),
      ],
    });
    await expect(fetchGuardianReport('u_123', 'r_001')).resolves.toMatchObject({
      sections: { schedule: '치과' },
      completedTodos: 2,
      moodLevel: 'good',
    });
    await expect(fetchGuardianReport('u_123', 'r_002')).resolves.toMatchObject({
      sections: {},
      completedTodos: null,
      moodLevel: null,
    });
  });

  it('없는 요약은 null', async () => {
    respond(200, { reports: [view('r_001')] });
    await expect(fetchGuardianReport('u_123', 'r_404')).resolves.toBeNull();
  });

  it('아직 안 보낸 요약(sent_at 없음)은 목록에도 상세에도 없음', async () => {
    respond(200, { reports: [view('r_001'), view('r_002', {}, null)] });
    await expect(fetchGuardianReport('u_123', 'r_002')).resolves.toBeNull();
    respond(200, { reports: [view('r_001'), view('r_002', {}, null)] });
    await expect(fetchGuardianReports('u_123')).resolves.toHaveLength(1);
  });
});
