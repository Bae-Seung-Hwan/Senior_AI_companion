/** 라우트 파라미터 하나. 같은 이름 파라미터가 겹치면 배열로 올 수 있어서 첫 값만 씀 */
export function firstParam(raw: string | string[] | undefined): string {
  return (Array.isArray(raw) ? raw[0] : raw) ?? '';
}
