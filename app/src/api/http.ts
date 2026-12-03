import { Api } from '@/api/config';

/** 명세 공통 에러 형식 {"error": {"code", "message"}}를 받은 오류. 네트워크 실패는 code "NETWORK" */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function getJson<T>(url: string, timeoutMs = Api.timeoutMs): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let res: Response;
  let body: unknown;
  try {
    try {
      res = await fetch(url, { headers: { Accept: 'application/json' }, signal: controller.signal });
    } catch {
      throw new ApiError(0, 'NETWORK', '서버에 연결하지 못했어요');
    }
    // 본문을 다 받을 때까지 시간 제한 안 (헤더만 오고 본문이 멈추는 경우)
    body = await Promise.race([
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
    const err = (body as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ApiError(res.status, err?.code ?? 'HTTP_ERROR', err?.message ?? `HTTP ${res.status}`);
  }
  return body as T;
}
