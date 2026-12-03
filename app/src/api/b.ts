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

export type MoodLevel = 'good' | 'normal' | 'low';

/**
 * 보호자 화면에 실제로 보이는 요약 (공유 범위를 적용한 모양, mock `guardian_view`).
 * 공유하지 않은 항목은 아예 없음: sections에 키가 없고, completedTodos·moodLevel은 null.
 */
export type GuardianReport = {
  reportId: string;
  date: string;
  brief: string;
  sections: Partial<Record<'schedule' | 'health' | 'mood', string>>;
  /** 끝낸 할 일 수. 일정을 공유했을 때만 */
  completedTodos: number | null;
  /** 하루 기분. 기분을 공유했을 때만 */
  moodLevel: MoodLevel | null;
};

type MockGuardianView = {
  report_id: string;
  date: string;
  brief: string;
  sections: GuardianReport['sections'];
  stats: { conversation_count?: number; completed_todos?: number };
  mood_level?: MoodLevel;
};

/**
 * 보호자가 **받은** 요약만 (`sent_at`이 있는 것). mock은 아직 안 보낸 요약(무료 등급 주 1회 묶음 `scheduled`,
 * 방해 금지 `queued`)도 돌려주는데, 그것까지 보이면 무료 등급인데 A가 보내자마자 홈에 뜹니다 (#76 G2, #83 A 리뷰)
 */
export async function fetchGuardianReports(seniorId: string): Promise<GuardianReport[]> {
  const data = await getJson<{ reports: { sent_at: string | null; guardian_view: MockGuardianView }[] }>(
    `${Api.report}/guardian-reports?user_id=${encodeURIComponent(seniorId)}`,
  );
  return data.reports
    .filter((r) => r.sent_at)
    .map(({ guardian_view: v }) => ({
      reportId: v.report_id,
      date: v.date,
      brief: v.brief,
      sections: v.sections,
      completedTodos: v.stats?.completed_todos ?? null,
      moodLevel: v.mood_level ?? null,
    }))
    .sort((a, b) => b.date.localeCompare(a.date));
}

/**
 * G3 요약 하나. mock에는 하나만 주는 GET이 없어서 목록에서 찾습니다. 없으면 null.
 * TODO: B 앱 API `GET /guardian/reports/{id}`(가칭, #76)가 생기면 그걸로. 그 API가 "열어 본 기록"도 남김
 */
export async function fetchGuardianReport(seniorId: string, reportId: string): Promise<GuardianReport | null> {
  const reports = await fetchGuardianReports(seniorId);
  return reports.find((r) => r.reportId === reportId) ?? null;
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
   * undefined면 서버가 알려 주지 않음 (#76 전의 mock)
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

/** G5 긴급 알림 상세에 그리는 값 (명세 4-1 + 보호자 앱 전용 phone) */
export type GuardianAlertDetail = GuardianAlert & {
  /** A가 코드로 만든 한 줄 설명. 그대로 보여 줌 */
  reason: string;
  /** 세부 종류 (예: self_harm, fall). 명세 4-1 선택 필드 제안(#68)이라 없을 수 있음 */
  category: string | null;
  /** 사기 received / about_to_act / already_acted, 응급 acute / mild / recent. 없을 수 있음 */
  stage: string | null;
  /** 감지 시각 (어르신 시간대) */
  detectedAt: string | null;
  /** 근거 발화. 잠금 화면에는 넣지 않고 앱에서만 */
  evidenceText: string | null;
  /** 어르신의 긴급 알림 동의(emergency_alert). 모르면 null → 근거 발화를 보이지 않음 */
  emergencyAlertConsent: boolean | null;
  /** 어르신 번호. 없으면 null (카카오·애플·구글 가입이면 비어 있을 수 있음) */
  phone: string | null;
};

/**
 * 알림 하나. mock 전용 `GET /alerts/{alert_id}`. 없는 알림이면 null.
 * 실제 B 앱 API는 `GET /guardian/alerts/{id}`(가칭, #76): phone을 함께 주고, 열면 "열어 본 기록"을 남김.
 * mock의 GET은 아무것도 바꾸지 않아서, 열어 본 기록은 따로 `markAlertOpened`로 남깁니다.
 */
export async function fetchGuardianAlert(alertId: string): Promise<GuardianAlertDetail | null> {
  let a: {
    alert_id: string;
    type: AlertType;
    severity: 'high' | 'medium';
    user_response: string;
    received_at: string;
    reason: string;
    category: string | null;
    stage: string | null;
    detected_at: string | null;
    evidence: { text: string } | null;
    phone: string | null;
  };
  try {
    a = await getJson(`${Api.alert}/alerts/${encodeURIComponent(alertId)}`);
  } catch (e) {
    // 없는 알림만 null. 경로가 없을 때의 404(설정 문제, 예전 mock)는 오류로 보여서 가리지 않음
    const err = e as { status?: number; code?: string };
    if (err.status === 404 && err.code === 'NOT_FOUND') return null;
    throw e;
  }
  return {
    alertId: a.alert_id,
    type: a.type,
    severity: a.severity,
    userResponse: a.user_response,
    receivedAt: a.received_at,
    reason: a.reason,
    category: a.category ?? null,
    stage: a.stage ?? null,
    detectedAt: a.detected_at ?? null,
    evidenceText: a.evidence?.text ?? null,
    // TODO: 실제 API에서 긴급 알림 동의(emergency_alert) 값을 받으면 그걸로. mock엔 동의 값이 없어 일단 숨김
    emergencyAlertConsent: null,
    phone: a.phone ?? null,
  };
}

/**
 * 보호자가 G5에서 알림을 봤다고 남김 (#76 "열어 본 기록"). mock 전용 `POST /alerts/{alert_id}/opened`:
 * 아직 안 보낸 줄(5분 뒤 재알림, 방해 금지로 미룬 알림·후속 푸시)을 모두 취소하고 처음 연 시각을 `opened_at`에 남김.
 * 다시 불러도 취소만 다시 하고 처음 시각은 그대로라 여러 번 불러도 됩니다.
 * TODO: 실제 B 앱 API에서는 `GET /guardian/alerts/{id}`가 이걸 같이 하므로 이 호출을 지움
 */
export async function markAlertOpened(alertId: string): Promise<void> {
  await sendJson('POST', `${Api.alert}/alerts/${encodeURIComponent(alertId)}/opened`);
}
