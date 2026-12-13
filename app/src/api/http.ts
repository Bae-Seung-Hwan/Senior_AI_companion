import { Api } from '@/api/config';

/**
 * 명세 공통 에러 형식 {"error": {"code", "message"}}를 받은 오류. 네트워크 실패는 code "NETWORK".
 * detail: error 안의 나머지 칸 (예: `409 DUPLICATE_TODO`의 `existing_todo_id`)
 */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly detail: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export function getJson<T>(url: string, timeoutMs = Api.timeoutMs): Promise<T> {
  return requestJson<T>('GET', url, undefined, timeoutMs);
}

/** 기록을 남기는 호출 (POST·DELETE 등). 본문은 JSON. 시간 초과·에러 처리는 getJson과 같음 */
export function sendJson<T>(
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  url: string,
  body?: unknown,
  timeoutMs = Api.timeoutMs,
): Promise<T> {
  return requestJson<T>(method, url, body, timeoutMs);
}

async function requestJson<T>(method: string, url: string, body: unknown, timeoutMs: number): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let res: Response;
  let data: unknown;
  try {
    try {
      res = await fetch(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      });
    } catch {
      throw new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요');
    }
    // 본문을 다 받을 때까지 시간 제한 안 (헤더만 오고 본문이 멈추는 경우)
    data = await Promise.race([
      res.json().catch(() => null),
      new Promise<never>((_, reject) => {
        if (controller.signal.aborted) reject(new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요'));
        controller.signal.addEventListener('abort', () => reject(new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요')));
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string } & Record<string, unknown> } | null)?.error;
    const { code, message, ...detail } = err ?? {};
    throw new ApiError(res.status, code ?? 'HTTP_ERROR', message ?? `HTTP ${res.status}`, detail);
  }
  return data as T;
}
