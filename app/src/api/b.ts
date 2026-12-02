/**
 * B 서버 호출. 할 일은 mock의 어르신 앱용 API(`GET /senior/todos` 등, #46)를,
 * 나머지는 mock의 확인용 GET을 씁니다 (`tools/mocks/README.md`).
 * 실제 B 앱 API(`GET /guardian/seniors` 등, #76·#77 구성안)가 생기면
 * 이 파일만 바꾸고 화면은 그대로 둡니다.
 */
import { Api } from '@/api/config';
import { getJson, sendJson } from '@/api/http';

export type TimeHint = 'morning' | 'noon' | 'evening' | 'bedtime';
export type TodoKind = 'medication' | 'appointment' | 'task';

/** 할 일의 **그날 회차** 하나 (T1 한 줄). 반복 할 일은 날마다 따로 끝냄 */
export type Todo = {
  todoId: string;
  kind: TodoKind;
  title: string;
  /** 어느 날 회차인지 ("YYYY-MM-DD", 사용자 시간대) */
  occurrenceDate: string;
  /** 그 회차의 시각 (ISO 8601, 시간대 포함). `time_hint`는 기본 시각으로 바꾼 값. 시각 미정이면 null */
  at: string | null;
  timeHint: TimeHint | null;
  repeat: { freq: 'daily' | 'weekly'; weekdays?: string[] | null } | null;
  /** 끝낸 시각 (ISO 8601). 안 끝냈으면 null */
  completedAt: string | null;
};

type SeniorTodoRow = {
  todo_id: string;
  kind: TodoKind;
  title: string;
  occurrence_date: string;
  time_hint: TimeHint | null;
  repeat: Todo['repeat'];
  at: string | null;
  completed: boolean;
  completed_at: string | null;
};

/** 그날(기본 오늘)의 회차 목록 (T1). date는 "YYYY-MM-DD" */
export async function fetchTodos(userId: string, date?: string): Promise<Todo[]> {
  const query = `user_id=${encodeURIComponent(userId)}${date ? `&date=${encodeURIComponent(date)}` : ''}`;
  const data = await getJson<{ date: string; todos: SeniorTodoRow[] }>(`${Api.todo}/senior/todos?${query}`);
  return data.todos.map((t) => ({
    todoId: t.todo_id,
    kind: t.kind,
    title: t.title,
    occurrenceDate: t.occurrence_date,
    at: t.at,
    timeHint: t.time_hint,
    repeat: t.repeat,
    completedAt: t.completed ? t.completed_at : null,
  }));
}

/**
 * 오늘 회차를 끝냄 (T1 "먹었어요"·"다녀왔어요"·"했어요" → DB `todo_completions`, `source: "tap"`).
 * 같은 회차를 두 번 보내도 기록은 하나이고 처음 끝낸 시각이 돌아옵니다. requestId는 누를 때마다 새로.
 * 돌려주는 값: 서버에 적힌 끝낸 시각
 */
export async function completeTodo(
  userId: string,
  todo: Pick<Todo, 'todoId' | 'occurrenceDate'>,
  requestId: string,
): Promise<string> {
  const data = await sendJson<{ completed_at: string }>(
    'POST',
    `${Api.todo}/senior/todos/${encodeURIComponent(todo.todoId)}/completions`,
    { request_id: requestId, user_id: userId, occurrence_date: todo.occurrenceDate, source: 'tap' },
  );
  return data.completed_at;
}

/** 끝냄 되돌리기 (T2 "아직 안 먹었어요", 오늘 회차만). T2 화면을 만들 때 씀 */
export async function undoTodoDone(userId: string, todo: Pick<Todo, 'todoId' | 'occurrenceDate'>): Promise<void> {
  await sendJson(
    'DELETE',
    `${Api.todo}/senior/todos/${encodeURIComponent(todo.todoId)}/completions/${encodeURIComponent(todo.occurrenceDate)}?user_id=${encodeURIComponent(userId)}`,
  );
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
