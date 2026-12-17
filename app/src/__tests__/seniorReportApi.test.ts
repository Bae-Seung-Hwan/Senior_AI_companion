import { fetchSeniorReport, fetchSeniorReports } from '@/api/b';

// B `server-b/connect/senior_reports.py`(#121)가 실제로 주는 모양에 맞춰 봄 (#48)
const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function respond(status: number, body: unknown) {
  const fn = jest.fn().mockResolvedValue({ ok: status < 400, status, json: async () => body });
  globalThis.fetch = fn;
  return fn;
}

describe('fetchSeniorReports (B GET /senior/reports)', () => {
  it('REPORT_URL로 부르고 next_before는 무시함', async () => {
    const fetch = respond(200, {
      reports: [{ report_id: 'r_2', date: '2026-12-08', brief: '산책하셨어요' }],
      next_before: '2026-12-08',
    });
    expect(await fetchSeniorReports('u_123')).toEqual([{ reportId: 'r_2', date: '2026-12-08', brief: '산책하셨어요' }]);
    expect(fetch.mock.calls[0][0]).toBe('http://127.0.0.1:8048/senior/reports?user_id=u_123');
  });
});

describe('fetchSeniorReport (B GET /senior/reports/{id})', () => {
  it('빈 칸이 빠지고 보호자가 있는 응답', async () => {
    const fetch = respond(200, {
      report_id: 'r_2', date: '2026-12-08', brief: '산책하셨어요',
      sections: { schedule: '병원 다녀오심' },
      completed_todos: 2,
      shared: { schedule: 'delivered', health: 'pending', mood: 'private' },
      guardian_label: '가족',
    });
    expect(await fetchSeniorReport('u_123', 'r_2')).toEqual({
      reportId: 'r_2', date: '2026-12-08', brief: '산책하셨어요',
      sections: { schedule: '병원 다녀오심' },
      completedTodos: 2,
      shared: { schedule: 'delivered', health: 'pending', mood: 'private' },
      guardianLabel: '가족',
    });
    expect(fetch.mock.calls[0][0]).toBe('http://127.0.0.1:8048/senior/reports/r_2?user_id=u_123');
  });

  it('보호자 없음: shared·guardian_label null, completed_todos null', async () => {
    respond(200, {
      report_id: 'r_3', date: '2026-12-09', brief: 'b', sections: {},
      completed_todos: null, shared: null, guardian_label: null,
    });
    expect(await fetchSeniorReport('u_123', 'r_3')).toMatchObject({ completedTodos: null, shared: null, guardianLabel: null });
  });

  it('B의 NOT_FOUND는 null, ROUTE_NOT_FOUND·NOT_SENIOR는 오류', async () => {
    respond(404, { error: { code: 'NOT_FOUND', message: '없는 report_id입니다' } });
    expect(await fetchSeniorReport('u_123', 'r_x')).toBeNull();
    respond(404, { error: { code: 'ROUTE_NOT_FOUND', message: 'x' } });
    await expect(fetchSeniorReport('u_123', 'r_x')).rejects.toThrow();
    respond(403, { error: { code: 'NOT_SENIOR', message: 'x' } });
    await expect(fetchSeniorReport('u_123', 'r_x')).rejects.toThrow();
  });
});
