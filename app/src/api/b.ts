/**
 * B 서버 호출. 할 일은 mock의 어르신 앱용 API(`GET /senior/todos` 등, #46)를,
 * 나머지는 mock의 확인용 GET을 씁니다 (`tools/mocks/README.md`).
 * 실제 B 앱 API(`GET /guardian/seniors` 등, #76·#77 구성안)가 생기면
 * 이 파일만 바꾸고 화면은 그대로 둡니다.
 */
import type { Meetup } from '@/api/companion';
import { Api } from '@/api/config';
import { ApiError, getJson, sendJson } from '@/api/http';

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

/** 끝냄 되돌리기 (T2 "아직 안 먹었어요", 오늘 회차만) */
export async function undoTodoDone(userId: string, todo: Pick<Todo, 'todoId' | 'occurrenceDate'>): Promise<void> {
  await sendJson(
    'DELETE',
    `${Api.todo}/senior/todos/${encodeURIComponent(todo.todoId)}/completions/${encodeURIComponent(todo.occurrenceDate)}?user_id=${encodeURIComponent(userId)}`,
  );
}

// ─── T2~T4: 상세·손으로 추가·고치기·지우기 ─────────────
// B 서버(`server-b/`, #89)에만 있는 API입니다 (mock에는 없음). 앱은 `EXPO_PUBLIC_TODO_URL`로 B 서버에 붙입니다.

export type Repeat = NonNullable<Todo['repeat']>;

/** 할 일 하나의 모양 (등록·고치기에 보내는 값). 칸 이름은 명세 1과 같은 뜻 */
export type TodoFields = {
  kind: TodoKind;
  title: string;
  /** 한 번짜리는 그날, 반복은 시작일 ("YYYY-MM-DD") */
  date: string;
  /** "HH:MM". timeHint와 둘 중 하나만. 둘 다 null이면 시각 미정 (알림 없음) */
  time: string | null;
  timeHint: TimeHint | null;
  repeat: Repeat | null;
};

/** T2 상세 (B `GET /senior/todos/{id}`, server-b/README.md "상세 응답") */
export type TodoDetail = TodoFields & {
  todoId: string;
  sourceType: 'voice' | 'manual' | string;
  /** 그 할 일의 시각 "HH:MM" (`time_hint`는 기본 시각으로 바꾼 값). null이면 시각 미정 */
  clock: string | null;
  /** 다음에 알릴 시각 (ISO). 끝낸 회차·지난 시각은 건너뜀. 지난 한 번짜리면 null */
  nextAt: string | null;
  /** nextAt에 폰으로 실제 알림이 가는지. B에 폰으로 보내는 발송기가 없으면 늘 false (없는 칸도 false로 봄) */
  reminder: boolean;
  /** 오늘 회차 (없으면 null) */
  today: { occurrenceDate: string; at: string | null; completedAt: string | null } | null;
  /** 반복만: 이번 주 월~일 */
  week: { date: string; occurs: boolean; completed: boolean }[] | null;
  /** 말로 등록한 것만: 그때 하신 말 (어르신 본인에게만) */
  spoken: { originalText: string; saidOn: string } | null;
};

type DetailRow = {
  todo_id: string;
  kind: TodoKind;
  title: string;
  date: string;
  time: string | null;
  time_hint: TimeHint | null;
  repeat: Repeat | null;
  source_type: string;
  clock: string | null;
  next_at: string | null;
  reminder?: boolean;
  today: { occurrence_date: string; at: string | null; completed: boolean; completed_at: string | null } | null;
  week: { date: string; occurs: boolean; completed: boolean }[] | null;
  spoken: { original_text: string; said_on: string } | null;
};

function toDetail(d: DetailRow): TodoDetail {
  return {
    todoId: d.todo_id,
    kind: d.kind,
    title: d.title,
    date: d.date,
    time: d.time,
    timeHint: d.time_hint,
    repeat: d.repeat,
    sourceType: d.source_type,
    clock: d.clock,
    nextAt: d.next_at,
    reminder: d.reminder === true,
    today: d.today && {
      occurrenceDate: d.today.occurrence_date,
      at: d.today.at,
      completedAt: d.today.completed ? d.today.completed_at : null,
    },
    week: d.week,
    spoken: d.spoken && { originalText: d.spoken.original_text, saidOn: d.spoken.said_on },
  };
}

/** 없는 할 일(지운 것, 남의 것 포함)이면 null */
export async function fetchTodoDetail(userId: string, todoId: string): Promise<TodoDetail | null> {
  try {
    const d = await getJson<DetailRow>(
      `${Api.todo}/senior/todos/${encodeURIComponent(todoId)}?user_id=${encodeURIComponent(userId)}`,
    );
    return toDetail(d);
  } catch (e) {
    // 없는 할 일만 null. 경로가 없을 때의 404(mock에 붙은 경우 등 설정 문제)는 오류로 보여서 가리지 않음
    if (e instanceof ApiError && e.status === 404 && e.code === 'TODO_NOT_FOUND') return null;
    throw e;
  }
}

function fieldsBody(f: Partial<TodoFields>) {
  return {
    ...(f.kind !== undefined && { kind: f.kind }),
    ...(f.title !== undefined && { title: f.title }),
    ...(f.date !== undefined && { date: f.date }),
    // time·time_hint는 B에서 한 묶음이라 하나라도 바꾸면 둘 다 보냄
    ...((f.time !== undefined || f.timeHint !== undefined) && { time: f.time ?? null, time_hint: f.timeHint ?? null }),
    ...(f.repeat !== undefined && { repeat: f.repeat }),
  };
}

/** 손으로 추가 (T3, `source_type: "manual"`). requestId는 누를 때마다 새로, 다시 보낼 때만 같은 값 */
export async function createTodo(
  userId: string,
  fields: TodoFields,
  requestId: string,
): Promise<{ todoId: string; nextAt: string | null; reminder: boolean }> {
  const data = await sendJson<{ todo_id: string; next_at: string | null; reminder?: boolean }>(
    'POST',
    `${Api.todo}/senior/todos`,
    {
      request_id: requestId,
      user_id: userId,
      ...fieldsBody(fields),
    },
  );
  return { todoId: data.todo_id, nextAt: data.next_at, reminder: data.reminder === true };
}

/** 고치기 (T3). 바꾼 칸만 보냄. 돌려주는 값은 상세와 같은 모양 */
export async function updateTodo(userId: string, todoId: string, changes: Partial<TodoFields>): Promise<TodoDetail> {
  const d = await sendJson<DetailRow>('PATCH', `${Api.todo}/senior/todos/${encodeURIComponent(todoId)}`, {
    user_id: userId,
    ...fieldsBody(changes),
  });
  return toDetail(d);
}

/** 지우기 (T4). 이미 지운 할 일이어도 성공 (응답을 못 받고 다시 누른 경우) */
export async function deleteTodo(userId: string, todoId: string): Promise<void> {
  await sendJson(
    'DELETE',
    `${Api.todo}/senior/todos/${encodeURIComponent(todoId)}?user_id=${encodeURIComponent(userId)}`,
  );
}

export type MoodLevel = 'good' | 'normal' | 'low';

const guardianQuery = (guardianId: string) => `user_id=${encodeURIComponent(guardianId)}`;

/**
 * 화면에서 부를 내 호칭 ("김순자 님"). B `GET /senior/profile` (#39, 앱 토큰 경로).
 * `GET /users/{id}`(명세 7)는 서버 키가 필요해서 앱에서는 못 씀. 호칭이 없으면 내 정보 화면처럼 "성함 + 님"
 */
export async function fetchMyName(userId: string): Promise<string> {
  const p = await fetchProfile(userId);
  return p.displayName || `${p.name.trim()} 님`;
}

/** 보호자와 연결된 어르신 하나. 호칭(없으면 B가 실명 + " 님")과 번호(없으면 null) */
export type GuardianSenior = { seniorId: string; seniorName: string; phone: string | null };

/** G1: 연결된 어르신 목록, 연결한 순서대로 (B `GET /guardian/seniors`). G3 전화 버튼도 이 번호를 씀 */
export async function fetchGuardianSeniors(guardianId: string): Promise<GuardianSenior[]> {
  const data = await getJson<{ seniors: { senior_id: string; senior_name: string; phone: string | null }[] }>(
    `${Api.user}/guardian/seniors?${guardianQuery(guardianId)}`,
  );
  return data.seniors.map((s) => ({ seniorId: s.senior_id, seniorName: s.senior_name, phone: s.phone }));
}

/** 목록에서 그 어르신. 연결이 끊겼거나 못 받았으면 null (화면은 "어르신", 전화 버튼은 안내) */
export async function fetchGuardianSenior(guardianId: string, seniorId: string): Promise<GuardianSenior | null> {
  return (await fetchGuardianSeniors(guardianId)).find((s) => s.seniorId === seniorId) ?? null;
}

/** G2 목록·G1 홈 카드의 요약 한 줄. 날짜 + brief만 (기분·일정 미리보기 없음) */
export type GuardianReportSummary = {
  reportId: string;
  date: string;
  brief: string;
  /** 보호자가 G3에서 처음 연 시각. null이면 아직 안 열어 봄 (G2 ● 표시) */
  openedAt: string | null;
};

/**
 * G3 요약 상세. 공유 범위를 적용한 모양이라 공유하지 않은 항목은 아예 없음:
 * sections에 키가 없고, completedTodos·moodLevel은 null.
 */
export type GuardianReport = GuardianReportSummary & {
  sections: Partial<Record<'schedule' | 'health' | 'mood', string>>;
  /** 끝낸 할 일 수. 일정을 공유했을 때만 */
  completedTodos: number | null;
  /** 하루 기분. 기분을 공유했을 때만 */
  moodLevel: MoodLevel | null;
};

/**
 * 보호자가 **받은** 요약, 최근 날짜부터 (G1·G2). B `GET /guardian/seniors/{senior_id}/reports?user_id=보호자`.
 * 아직 안 보낸 요약(무료 주 1회 `scheduled`, 방해 금지 `queued`)은 B가 빼고 줌 (#76 G2, #83 A 리뷰).
 * 연결된 어르신이 아니면 빈 목록. 보호자 계정이 아니면 403 NOT_GUARDIAN
 */
export async function fetchGuardianReports(guardianId: string, seniorId: string): Promise<GuardianReportSummary[]> {
  const data = await getJson<{ reports: { report_id: string; date: string; brief: string; opened_at: string | null }[] }>(
    `${Api.report}/guardian/seniors/${encodeURIComponent(seniorId)}/reports?${guardianQuery(guardianId)}`,
  );
  return data.reports.map((r) => ({ reportId: r.report_id, date: r.date, brief: r.brief, openedAt: r.opened_at ?? null }));
}

/**
 * G3 요약 하나. B `GET /guardian/reports/{report_id}?user_id=보호자`. 없거나 아직 안 받은 요약이면 null.
 * 아무것도 바꾸지 않음: 열어 본 기록은 화면을 보여 준 뒤 `markReportOpened`로 따로 (G5와 같음)
 */
export async function fetchGuardianReport(guardianId: string, reportId: string): Promise<GuardianReport | null> {
  let r: {
    report_id: string;
    date: string;
    brief: string;
    sections: GuardianReport['sections'];
    stats: { conversation_count?: number; completed_todos?: number };
    mood_level: MoodLevel | null;
    opened_at: string | null;
  };
  try {
    r = await getJson(`${Api.report}/guardian/reports/${encodeURIComponent(reportId)}?${guardianQuery(guardianId)}`);
  } catch (e) {
    // 없는 요약(NOT_FOUND)만 null. 경로가 없는 404(ROUTE_NOT_FOUND, 주소·포트 설정 문제)는 오류로 보여 줌
    const err = e as { status?: number; code?: string };
    if (err.status === 404 && err.code === 'NOT_FOUND') return null;
    throw e;
  }
  return {
    reportId: r.report_id,
    date: r.date,
    brief: r.brief,
    openedAt: r.opened_at ?? null,
    sections: r.sections ?? {},
    completedTodos: r.stats?.completed_todos ?? null,
    moodLevel: r.mood_level ?? null,
  };
}

/**
 * 보호자가 G3에서 요약을 봤다고 남김 (#76 "열어 본 기록"). B `POST /guardian/reports/{report_id}/opened` `{user_id}`:
 * 그 보호자의 아직 안 보낸 줄을 취소하고 처음 연 시각을 남김. 여러 번 불러도 처음 시각은 그대로
 */
export async function markReportOpened(guardianId: string, reportId: string): Promise<void> {
  await sendJson('POST', `${Api.report}/guardian/reports/${encodeURIComponent(reportId)}/opened`, { user_id: guardianId });
}

// ─── R1·R2: 어르신 본인의 하루 요약 (#30, 구성안 `docs/screens/senior-reports.md`) ─────────────
// B `GET /senior/reports`(#121)와 report mock의 같은 경로에 붙습니다 (`Api.report`, #48).

export type ReportSectionKey = 'schedule' | 'health' | 'mood';

/** 칸마다 보호자에게 간 상태: 받음 / 받을 예정(방해 금지·무료 주 1회) / 공유 안 함 */
export type ShareState = 'delivered' | 'pending' | 'private';

/** R2 목록 한 줄. 날짜 + brief만 */
export type SeniorReportSummary = { reportId: string; date: string; brief: string };

/** R1. 공유 범위로 거르지 않은 모든 칸 + 칸마다 공유 표시. `mood_level`은 받지 않음 (평가처럼 들려서) */
export type SeniorReport = SeniorReportSummary & {
  sections: Partial<Record<ReportSectionKey, string>>;
  /** 끝낸 할 일 수. 모르면 null */
  completedTodos: number | null;
  /** 연결된 보호자가 없으면 null (공유 표시 줄을 모두 뺌) */
  shared: Partial<Record<ReportSectionKey, ShareState>> | null;
  /** "따님" 같은 보호자 호칭 (B가 만듦). 보호자가 없으면 null */
  guardianLabel: string | null;
};

const seniorQuery = (userId: string) => `user_id=${encodeURIComponent(userId)}`;

const SHARE_STATES: readonly string[] = ['delivered', 'pending', 'private'];

/** 모르는 상태(B가 나중에 늘릴 수 있음)는 공유 안 함으로 봄: 보여 준 적 없는 것을 "보였어요"라고 하지 않게 */
function toShared(raw: Record<string, unknown> | null | undefined): SeniorReport['shared'] {
  if (!raw) return null;
  const out: NonNullable<SeniorReport['shared']> = {};
  for (const key of ['schedule', 'health', 'mood'] as const) {
    if (key in raw) out[key] = SHARE_STATES.includes(raw[key] as string) ? (raw[key] as ShareState) : 'private';
  }
  return out;
}

/** R2: 내 요약, 최근 날짜부터 (보호자에게 아직 안 간 것도). B `GET /senior/reports?user_id=` */
export async function fetchSeniorReports(userId: string): Promise<SeniorReportSummary[]> {
  const data = await getJson<{ reports: { report_id: string; date: string; brief: string }[] }>(
    `${Api.report}/senior/reports?${seniorQuery(userId)}`,
  );
  // shortcut: B 기본 limit(60)만 받고 next_before는 안 따라감, 지난 요약이 60개를 넘으면 페이지 넘기기 추가
  return data.reports.map((r) => ({ reportId: r.report_id, date: r.date, brief: r.brief }));
}

/** R1: 요약 하나. B `GET /senior/reports/{report_id}?user_id=`. 없거나 남의 요약이면 null */
export async function fetchSeniorReport(userId: string, reportId: string): Promise<SeniorReport | null> {
  let r: {
    report_id: string;
    date: string;
    brief: string;
    sections: SeniorReport['sections'] | null;
    completed_todos: number | null;
    shared: Record<string, unknown> | null;
    guardian_label: string | null;
  };
  try {
    r = await getJson(`${Api.report}/senior/reports/${encodeURIComponent(reportId)}?${seniorQuery(userId)}`);
  } catch (e) {
    // 없는 요약(NOT_FOUND)만 null. 경로가 없는 404(ROUTE_NOT_FOUND, 주소·포트 설정 문제)는 오류로 보여 줌
    if (e instanceof ApiError && e.status === 404 && e.code === 'NOT_FOUND') return null;
    throw e;
  }
  return {
    reportId: r.report_id,
    date: r.date,
    brief: r.brief,
    sections: r.sections ?? {},
    completedTodos: r.completed_todos ?? null,
    shared: toShared(r.shared),
    guardianLabel: r.shared ? (r.guardian_label ?? null) : null,
  };
}

export type AlertType = 'fraud' | 'emergency';
export type GuardianAlert = {
  alertId: string;
  type: AlertType;
  severity: 'high' | 'medium';
  userResponse: string;
  receivedAt: string;
  /** 감지 시각 (어르신 시간대). 이전 응답에는 없을 수 있음 */
  detectedAt?: string | null;
  /**
   * 보호자가 앱에서 처음 연 시각. null이면 아직 안 열어 봄.
   * undefined면 서버가 알려 주지 않음 (#76 전의 mock)
   */
  openedAt?: string | null;
};

type AlertRow = {
  alert_id: string;
  type: AlertType;
  severity: 'high' | 'medium';
  user_response: string;
  received_at: string;
  detected_at?: string | null;
  opened_at?: string | null;
};

function alertFromRow(a: AlertRow): GuardianAlert {
  return {
    alertId: a.alert_id,
    type: a.type,
    severity: a.severity,
    userResponse: a.user_response,
    receivedAt: a.received_at,
    ...(a.detected_at !== undefined && { detectedAt: a.detected_at }),
    ...(a.opened_at !== undefined && { openedAt: a.opened_at }),
  };
}

/**
 * 한 어르신의 알림, 최근 것부터 (G1 진행 중 배너·G4 기록). B `GET /guardian/seniors/{senior_id}/alerts?user_id=보호자`.
 * 연결된 어르신이 아니면 빈 목록. 보호자 계정이 아니면 403 NOT_GUARDIAN
 */
export async function fetchAlerts(guardianId: string, seniorId: string): Promise<GuardianAlert[]> {
  const data = await getJson<{ alerts: AlertRow[] }>(
    `${Api.alert}/guardian/seniors/${encodeURIComponent(seniorId)}/alerts?${guardianQuery(guardianId)}`,
  );
  return data.alerts.map(alertFromRow);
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
 * 알림 하나 (G5). B `GET /guardian/alerts/{alert_id}?user_id=보호자`. 없거나 연결되지 않은 어르신의 알림이면 null.
 * 아무것도 바꾸지 않음: 열어 본 기록(재알림 취소)은 화면을 보여 준 뒤 `markAlertOpened`로 따로 (#86)
 */
export async function fetchGuardianAlert(guardianId: string, alertId: string): Promise<GuardianAlertDetail | null> {
  let a: AlertRow & {
    reason: string;
    category: string | null;
    stage: string | null;
    detected_at: string | null;
    evidence: { text: string } | null;
    emergency_alert_consent?: boolean | null;
    phone: string | null;
  };
  try {
    a = await getJson(`${Api.alert}/guardian/alerts/${encodeURIComponent(alertId)}?${guardianQuery(guardianId)}`);
  } catch (e) {
    // 없는 알림(NOT_FOUND)만 null. 경로가 없을 때의 404(ROUTE_NOT_FOUND, 주소·포트 설정 문제)는 오류로 보여서 가리지 않음
    const err = e as { status?: number; code?: string };
    if (err.status === 404 && err.code === 'NOT_FOUND') return null;
    throw e;
  }
  return {
    ...alertFromRow(a),
    reason: a.reason,
    category: a.category ?? null,
    stage: a.stage ?? null,
    detectedAt: a.detected_at ?? null,
    evidenceText: a.evidence?.text ?? null,
    // B는 동의했을 때만 evidence를 줌. 칸이 없는 옛 응답이면 null → 근거 발화를 보이지 않음
    emergencyAlertConsent: a.emergency_alert_consent ?? null,
    phone: a.phone ?? null,
  };
}

/**
 * 보호자가 G5에서 알림을 봤다고 남김 (#76 "열어 본 기록"). B `POST /guardian/alerts/{alert_id}/opened` `{user_id}`:
 * 그 보호자의 아직 안 보낸 줄(5분 뒤 재알림, 방해 금지로 미룬 알림·후속 푸시)을 취소하고 처음 연 시각을 남김.
 * 다시 불러도 취소만 다시 하고 처음 시각은 그대로라 여러 번 불러도 됩니다.
 */
export async function markAlertOpened(guardianId: string, alertId: string): Promise<void> {
  await sendJson('POST', `${Api.alert}/guardian/alerts/${encodeURIComponent(alertId)}/opened`, { user_id: guardianId });
}

/** 공유 항목 (#41). share_*는 보호자 요약에 보일 칸, emergency_alert는 긴급 알림 때 근거 발화 */
export type SharingItem = 'share_schedule' | 'share_health' | 'share_mood' | 'emergency_alert';
export type Sharing = Record<SharingItem, boolean>;

type SharingRow = { sharing: Partial<Record<SharingItem, { granted: boolean }>> };
const toSharing = (d: SharingRow): Sharing => ({
  share_schedule: d.sharing.share_schedule?.granted === true,
  share_health: d.sharing.share_health?.granted === true,
  share_mood: d.sharing.share_mood?.granted === true,
  emergency_alert: d.sharing.emergency_alert?.granted === true,
});

/** 내 공유 범위. B `GET /senior/sharing?user_id=`. 한 번도 정하지 않은 항목은 꺼짐 */
export async function fetchSharing(userId: string): Promise<Sharing> {
  return toSharing(await getJson<SharingRow>(`${Api.user}/senior/sharing?user_id=${encodeURIComponent(userId)}`));
}

/** 한 항목 켜고 끄기. B `PATCH /senior/sharing` (이력은 B가 남김). 바뀐 뒤 전체 값을 돌려줌 */
export async function setSharing(userId: string, item: SharingItem, on: boolean): Promise<Sharing> {
  return toSharing(
    await sendJson<SharingRow>('PATCH', `${Api.user}/senior/sharing`, { user_id: userId, sharing: { [item]: on } }),
  );
}

/** 어르신 프로필 (#39). 이름은 실명(필수), 호칭은 AI·보호자 화면이 부르는 말 (예: "김영자 님") */
export type Profile = {
  userId: string;
  name: string;
  displayName: string | null;
  birthYear: number | null;
  regionCode: string | null;
  regionName: string | null;
};
export type ProfileFields = Pick<Profile, 'name' | 'displayName' | 'birthYear' | 'regionCode'>;

type ProfileRow = {
  user_id: string;
  name: string;
  display_name: string | null;
  birth_year: number | null;
  region_code: string | null;
  region_name: string | null;
};
const toProfile = (r: ProfileRow): Profile => ({
  userId: r.user_id,
  name: r.name,
  displayName: r.display_name,
  birthYear: r.birth_year,
  regionCode: r.region_code,
  regionName: r.region_name,
});
const profileBody = (f: ProfileFields) => ({
  name: f.name,
  display_name: f.displayName,
  birth_year: f.birthYear,
  region_code: f.regionCode,
});

/** 어르신 가입. B `POST /senior/signup`. 이미 가입한 로그인이면 `409 ALREADY_SIGNED_UP` */
export async function signUpSenior(fields: ProfileFields): Promise<Profile> {
  return toProfile(await sendJson<ProfileRow>('POST', `${Api.user}/senior/signup`, profileBody(fields)));
}

/** 내 프로필. B `GET /senior/profile?user_id=` */
export async function fetchProfile(userId: string): Promise<Profile> {
  return toProfile(await getJson<ProfileRow>(`${Api.user}/senior/profile?user_id=${encodeURIComponent(userId)}`));
}

/** 프로필 고치기. B `PUT /senior/profile` (네 칸을 통째로 보냄) */
export async function saveProfile(userId: string, fields: ProfileFields): Promise<Profile> {
  return toProfile(
    await sendJson<ProfileRow>('PUT', `${Api.user}/senior/profile`, { user_id: userId, ...profileBody(fields) }),
  );
}

export type Region = { code: string; name: string };

/** 동네(행정동) 찾기. B `GET /regions?q=` */
export async function searchRegions(q: string): Promise<Region[]> {
  return (await getJson<{ regions: Region[] }>(`${Api.user}/regions?q=${encodeURIComponent(q)}`)).regions;
}

/** 관심사 (#53, 명세 2). originalText: 대화에서 나왔을 때 하신 말씀 (본인 화면에만, 손으로 넣은 것은 null) */
export type Interest = { name: string; source: 'voice' | 'manual'; addedAt: string; originalText: string | null };

type InterestRow = { name: string; source: Interest['source']; added_at: string; original_text?: string | null };
const toInterests = (d: { interests: InterestRow[] }): Interest[] =>
  d.interests.map((i) => ({ name: i.name, source: i.source, addedAt: i.added_at, originalText: i.original_text ?? null }));

/** 내 관심사. B `GET /senior/interests?user_id=` */
export async function fetchInterests(userId: string): Promise<Interest[]> {
  return toInterests(await getJson(`${Api.interest}/senior/interests?user_id=${encodeURIComponent(userId)}`));
}

/** 관심사 지우기. B `DELETE /senior/interests?user_id=&name=`. 지운 뒤 남은 목록. 지운 것은 90일 동안 대화로 다시 안 들어옴 */
export async function removeInterest(userId: string, name: string): Promise<Interest[]> {
  return toInterests(
    await sendJson(
      'DELETE',
      `${Api.interest}/senior/interests?user_id=${encodeURIComponent(userId)}&name=${encodeURIComponent(name)}`,
    ),
  );
}

// ─── 보호자 초대·연결 (#40). B와 user mock의 같은 경로 (`Api.user`) ───

/** 어르신에게 연결된 보호자. B `GET /senior/guardians` (#103) */
export type SeniorGuardian = { guardianId: string; relation: string | null; displayName: string | null; phone: string | null };

type SeniorGuardianRow = { guardian_id: string; relation: string | null; display_name: string | null; phone: string | null };
const toGuardians = (d: { guardians: SeniorGuardianRow[] }): SeniorGuardian[] =>
  d.guardians.map((g) => ({ guardianId: g.guardian_id, relation: g.relation, displayName: g.display_name, phone: g.phone }));

/** 내 보호자 목록, 연결한 순서. B `GET /senior/guardians?user_id=` */
export async function fetchSeniorGuardians(userId: string): Promise<SeniorGuardian[]> {
  return toGuardians(await getJson(`${Api.user}/senior/guardians?user_id=${encodeURIComponent(userId)}`));
}

/** 연결 끊기. B `DELETE /senior/guardians/{id}?user_id=`. 끊은 뒤 남은 목록. 보호자는 그때부터 요약·알림을 못 봄 */
export async function disconnectGuardian(userId: string, guardianId: string): Promise<SeniorGuardian[]> {
  return toGuardians(
    await sendJson(
      'DELETE',
      `${Api.user}/senior/guardians/${encodeURIComponent(guardianId)}?user_id=${encodeURIComponent(userId)}`,
    ),
  );
}

/** 초대 코드. 한 번만 쓰고 expiresAt(ISO 8601)이 지나면 못 씀 */
export type GuardianInvite = { code: string; relation: string | null; expiresAt: string };

/** 초대 코드 만들기. B `POST /senior/guardian-invites` */
export async function createGuardianInvite(userId: string, relation: string | null): Promise<GuardianInvite> {
  const r = await sendJson<{ code: string; relation: string | null; expires_at: string }>(
    'POST',
    `${Api.user}/senior/guardian-invites`,
    { user_id: userId, relation },
  );
  return { code: r.code, relation: r.relation, expiresAt: r.expires_at };
}

/** 처음 가입하는 보호자가 적는 칸. 이미 보호자 계정이 있으면(로그인 뒤) B가 무시함 */
export type GuardianSignup = { name: string; displayName: string | null; phone: string | null };
export type AcceptedInvite = { guardianId: string; seniorId: string; seniorName: string; relation: string | null };

/**
 * 초대 수락. B `POST /guardian/invites/accept`. 연결할 어르신은 코드로만 정해짐.
 * 오류 code: INVITE_NOT_FOUND(404) · INVITE_USED(409) · INVITE_EXPIRED(410) · ALREADY_LINKED(409)
 */
export async function acceptGuardianInvite(code: string, signup: GuardianSignup): Promise<AcceptedInvite> {
  const r = await sendJson<{ guardian_id: string; senior_id: string; senior_name: string; relation: string | null }>(
    'POST',
    `${Api.user}/guardian/invites/accept`,
    {
      code,
      name: signup.name,
      display_name: signup.displayName,
      phone: signup.phone,
    },
  );
  return { guardianId: r.guardian_id, seniorId: r.senior_id, seniorName: r.senior_name, relation: r.relation };
}

// ─── 동네 모임 (#55, `docs/meetups-api.md`). B 서버에만 있음 (`Api.meetup`) ───

type MeetupRow = {
  meetup_id: string;
  title: string;
  hobby: string;
  place_name: string;
  region_name: string;
  starts_at: string;
  capacity: number;
  joined_count: number;
};
const toMeetup = (m: MeetupRow): Meetup => ({
  meetupId: m.meetup_id,
  title: m.title,
  hobby: m.hobby,
  placeName: m.place_name,
  regionName: m.region_name,
  startsAt: m.starts_at,
  capacity: m.capacity,
  joinedCount: m.joined_count,
});

/** 목록이 빈 이유: 동네를 안 정함 / 관심사 없음 / 맞는 모임 없음 (명세 5) */
export type MeetupEmptyReason = 'no_region' | 'no_interest' | 'no_match';
export type MeetupList = { meetups: Meetup[]; emptyReason: MeetupEmptyReason | null };

/** 내 동네·관심사에 맞는 모임, 시작 빠른 순. 이미 참여한 모임은 빠짐. B `GET /senior/meetups` */
export async function fetchMeetups(userId: string): Promise<MeetupList> {
  const d = await getJson<{ meetups: MeetupRow[]; empty_reason: MeetupEmptyReason | null }>(
    `${Api.meetup}/senior/meetups?${seniorQuery(userId)}&limit=10`,
  );
  return { meetups: d.meetups.map(toMeetup), emptyReason: d.empty_reason };
}

/** hostActive: 주최자가 정지·탈퇴하지 않음. false면 가시기 전에 알려 드려야 함 */
export type JoinedMeetup = Meetup & { hostActive: boolean };

/** 참여 중인 모임 (내가 연 것 포함). B `GET /senior/meetups/joined` */
export async function fetchJoinedMeetups(userId: string): Promise<JoinedMeetup[]> {
  const d = await getJson<{ meetups: (MeetupRow & { host_active: boolean })[] }>(`${Api.meetup}/senior/meetups/joined?${seniorQuery(userId)}`);
  return d.meetups.map((m) => ({ ...toMeetup(m), hostActive: m.host_active }));
}

/** isOpen: 모집 중이고 아직 시작 전 (자리가 찼는지는 capacity·joinedCount로) */
export type MeetupDetail = JoinedMeetup & { isMember: boolean; isHost: boolean; isOpen: boolean };

/** 모임 하나. 없거나 나에게 보이지 않는 모임이면 null. B `GET /senior/meetups/{id}` */
export async function fetchMeetup(userId: string, meetupId: string): Promise<MeetupDetail | null> {
  try {
    const m = await getJson<MeetupRow & { host_active: boolean; is_member: boolean; is_host: boolean; is_open: boolean }>(
      `${Api.meetup}/senior/meetups/${encodeURIComponent(meetupId)}?${seniorQuery(userId)}`,
    );
    return { ...toMeetup(m), hostActive: m.host_active, isMember: m.is_member, isHost: m.is_host, isOpen: m.is_open };
  } catch (e) {
    if (e instanceof ApiError && e.status === 404 && e.code === 'MEETUP_NOT_FOUND') return null;
    throw e;
  }
}

/** 참여. 다시 눌러도 한 번만 들어감. 돌려주는 값: 지금 인원. 오류 code: MEETUP_FULL · MEETUP_CLOSED · MEETUP_NOT_FOUND */
export async function joinMeetup(userId: string, meetupId: string): Promise<number> {
  return changeMeetup(userId, meetupId, 'join');
}

/** 참여 취소. 돌려주는 값: 지금 인원. 이미 나갔으면 404 MEETUP_NOT_FOUND */
export async function leaveMeetup(userId: string, meetupId: string): Promise<number> {
  return changeMeetup(userId, meetupId, 'leave');
}

async function changeMeetup(userId: string, meetupId: string, action: 'join' | 'leave'): Promise<number> {
  const d = await sendJson<{ joined_count: number }>(
    'POST',
    `${Api.meetup}/senior/meetups/${encodeURIComponent(meetupId)}/${action}`,
    { user_id: userId },
  );
  return d.joined_count;
}
