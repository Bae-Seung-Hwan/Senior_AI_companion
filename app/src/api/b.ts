/**
 * B 서버 호출. 지금은 mock의 확인용 GET을 씁니다 (`tools/mocks/README.md`).
 * 실제 B 앱 API(`GET /senior/todos`, `GET /guardian/seniors` 등, #76·#77 구성안)가 생기면
 * 이 파일만 바꾸고 화면은 그대로 둡니다.
 */
import { Api } from '@/api/config';
import { getJson } from '@/api/http';

export type TimeHint = 'morning' | 'noon' | 'evening' | 'bedtime';
export type TodoKind = 'medication' | 'appointment' | 'task';

export type Todo = {
  todoId: string;
  kind: TodoKind;
  title: string;
  /** 다음 알림 시각 (ISO 8601, 시간대 포함). 시각 미정이면 null */
  nextAt: string | null;
  timeHint: TimeHint | null;
  repeat: { freq: 'daily' | 'weekly'; weekdays?: string[] | null } | null;
};

type MockTodo = {
  todo_id: string;
  kind: TodoKind;
  title: string;
  next_at: string | null;
  request: { time_hint: TimeHint | null; repeat: Todo['repeat'] };
};

export async function fetchTodos(userId: string): Promise<Todo[]> {
  const data = await getJson<{ todos: MockTodo[] }>(`${Api.todo}/todos?user_id=${encodeURIComponent(userId)}`);
  return data.todos.map((t) => ({
    todoId: t.todo_id,
    kind: t.kind,
    title: t.title,
    nextAt: t.next_at,
    timeHint: t.request.time_hint,
    repeat: t.request.repeat,
  }));
}

export type SeniorProfile = { userId: string; displayName: string | null };

export async function fetchSenior(userId: string): Promise<SeniorProfile> {
  const u = await getJson<{ user_id: string; display_name: string | null }>(
    `${Api.user}/users/${encodeURIComponent(userId)}`,
  );
  return { userId: u.user_id, displayName: u.display_name };
}

/** 보호자 화면에 실제로 보이는 요약 (공유 범위를 적용한 모양, mock `guardian_view`) */
export type GuardianReport = {
  reportId: string;
  date: string;
  brief: string;
  sections: Partial<Record<'schedule' | 'health' | 'mood', string>>;
};

/**
 * 보호자가 **받은** 요약만 (`sent_at`이 있는 것). mock은 아직 안 보낸 요약(무료 등급 주 1회 묶음 `scheduled`,
 * 방해 금지 `queued`)도 돌려주는데, 그것까지 보이면 무료 등급인데 A가 보내자마자 홈에 뜹니다 (#76 G2, #83 A 리뷰)
 */
export async function fetchGuardianReports(seniorId: string): Promise<GuardianReport[]> {
  const data = await getJson<{
    reports: {
      sent_at: string | null;
      guardian_view: { report_id: string; date: string; brief: string; sections: GuardianReport['sections'] };
    }[];
  }>(`${Api.report}/guardian-reports?user_id=${encodeURIComponent(seniorId)}`);
  return data.reports
    .filter((r) => r.sent_at)
    .map((r) => ({
      reportId: r.guardian_view.report_id,
      date: r.guardian_view.date,
      brief: r.guardian_view.brief,
      sections: r.guardian_view.sections,
    }))
    .sort((a, b) => b.date.localeCompare(a.date));
}

export type AlertType = 'fraud' | 'emergency';
export type GuardianAlert = {
  alertId: string;
  type: AlertType;
  severity: 'high' | 'medium';
  userResponse: string;
  receivedAt: string;
  /**
   * 보호자가 앱에서 처음 연 시각. null이면 아직 안 열어 봄.
   * undefined면 서버가 알려 주지 않음 (지금 mock은 #76이 들어가야 `opened_at`을 줌)
   */
  openedAt?: string | null;
};

export async function fetchAlerts(seniorId: string): Promise<GuardianAlert[]> {
  const data = await getJson<{
    alerts: {
      alert_id: string;
      type: AlertType;
      severity: 'high' | 'medium';
      user_response: string;
      received_at: string;
      opened_at?: string | null;
    }[];
  }>(`${Api.alert}/alerts?user_id=${encodeURIComponent(seniorId)}`);
  return data.alerts.map((a) => ({
    alertId: a.alert_id,
    type: a.type,
    severity: a.severity,
    userResponse: a.user_response,
    receivedAt: a.received_at,
    ...(a.opened_at !== undefined && { openedAt: a.opened_at }),
  }));
}
