import type { GuardianAlertDetail } from '@/api/b';
import { alertHeading, evidenceMode, guidance, helpLine, responseText } from '@/lib/guardianAlert';

function alert(over: Partial<GuardianAlertDetail> = {}): GuardianAlertDetail {
  return {
    alertId: 'al_001',
    type: 'emergency',
    severity: 'high',
    userResponse: 'pending',
    receivedAt: '2026-11-27T14:05:13+09:00',
    reason: '넘어지셨다고 하심',
    category: 'fall',
    stage: 'mild',
    detectedAt: '2026-11-27T14:05:12+09:00',
    evidenceText: '아까 화장실에서 넘어졌는데 견딜 만해',
    emergencyAlertConsent: true,
    phone: null,
    ...over,
  };
}

describe('responseText: #76 G5 "어르신 반응 문구" 표', () => {
  it.each([
    ['pending', '아직 대답하지 않으셨어요'],
    ['guardian_check_requested', '가족에게 확인해 보겠다고 하셨어요'],
    ['guardian_call_requested', '보호자 전화를 원하셨어요'],
    ['call_119_requested', '119 연결을 고르셨어요'],
    ['no_response', '대답이 없으셨어요'],
    ['helpline_requested', '109 상담 전화 연결을 고르셨어요'],
  ])('%s → %s', (userResponse, text) => {
    expect(responseText({ type: 'emergency', userResponse })).toBe(text);
    expect(responseText({ type: 'fraud', userResponse })).toBe(text);
  });

  it('dismissed: 응급은 "괜찮다고", 사기는 "괜찮다고"라고 쓰지 않음', () => {
    expect(responseText({ type: 'emergency', userResponse: 'dismissed' })).toBe('괜찮다고 하셨어요');
    expect(responseText({ type: 'fraud', userResponse: 'dismissed' })).toBe('확인은 필요 없다고 하셨어요');
  });

  it('모르는 값은 확인을 부탁하는 기본 문구 (선택을 지어내지 않고, 빈 줄도 아님)', () => {
    expect(responseText({ type: 'fraud', userResponse: 'something_new' })).toBe('어르신 반응을 확인해 주세요');
  });
});

describe('유형별 안내와 버튼', () => {
  it('사기: 112, stage가 없으면 기본 안내 + 이미 보낸 경우 안내 둘 다', () => {
    const a = alert({ type: 'fraud', category: 'family_impersonation', stage: null });
    expect(helpLine(a)).toEqual({ label: '112에 전화', number: '112' });
    expect(guidance(a)).toEqual([
      '돈을 보내거나 번호를 알려 드리기 전에 어르신께 전화해 사실인지 함께 확인해 주세요.',
      '이미 돈을 보내셨다면 은행과 112에 바로 알려 주세요.',
    ]);
  });

  it('사기 about_to_act는 기본 안내만, already_acted는 112·은행 안내', () => {
    expect(guidance(alert({ type: 'fraud', stage: 'about_to_act' }))).toHaveLength(1);
    expect(guidance(alert({ type: 'fraud', stage: 'about_to_act' }))[0]).toMatch(/^돈을 보내거나/);
    expect(guidance(alert({ type: 'fraud', stage: 'already_acted' }))).toEqual([
      '이미 돈을 보내셨다면 은행과 112에 바로 알려 주세요.',
    ]);
  });

  it('응급: 119', () => {
    const a = alert();
    expect(helpLine(a)).toEqual({ label: '119에 전화', number: '119' });
    expect(guidance(a)).toEqual(['지금 어르신께 전화해 상태를 여쭤봐 주세요. 연락이 닿지 않으면 119에 신고해 주세요.']);
  });

  it('응급 self_harm: 109', () => {
    const a = alert({ category: 'self_harm' });
    expect(helpLine(a)).toEqual({ label: '109에 전화', number: '109' });
    expect(guidance(a)).toEqual(['어르신께 먼저 전화해 이야기를 들어 주세요. 109에서도 상담할 수 있어요.']);
  });

  it('category 없는 응급은 일반 응급 버튼(119)', () => {
    expect(helpLine(alert({ category: null })).number).toBe('119');
  });
});

describe('evidenceMode: 근거 발화', () => {
  it('긴급 알림 동의를 켰을 때만. 끄거나 모르면 칸 자체가 없음', () => {
    expect(evidenceMode(alert({ emergencyAlertConsent: true }))).toBe('shown');
    expect(evidenceMode(alert({ emergencyAlertConsent: false }))).toBe('none');
    expect(evidenceMode(alert({ emergencyAlertConsent: null }))).toBe('none');
  });

  it('self_harm은 동의를 켰어도 한 번 더 눌러야 보임', () => {
    expect(evidenceMode(alert({ category: 'self_harm' }))).toBe('collapsed');
  });

  it('category 없는 응급은 self_harm일 수 있어 안전한 쪽(숨김)', () => {
    expect(evidenceMode(alert({ category: null }))).toBe('collapsed');
  });

  it('사기는 category가 없어도 바로 보임', () => {
    expect(evidenceMode(alert({ type: 'fraud', category: null }))).toBe('shown');
  });

  it('근거 발화가 비어 있으면 칸이 없음', () => {
    expect(evidenceMode(alert({ evidenceText: null }))).toBe('none');
  });
});

describe('alertHeading', () => {
  it('유형 · 날짜 시각 (숫자 시각 쓰지 않음)', () => {
    expect(alertHeading(alert(), '2026-11-27')).toBe('응급 · 오늘 오후 2시 5분');
    expect(alertHeading(alert({ type: 'fraud' }), '2026-11-28')).toBe('사기 의심 · 어제 오후 2시 5분');
  });
  it('기기 시간대로 바꾸지 않음', () => {
    expect(alertHeading(alert({ detectedAt: '2026-11-27T05:30:00+00:00' }), '2026-11-27')).toBe('응급 · 오늘 새벽 5시 반');
  });
  it('시각이 없으면 유형만', () => {
    expect(alertHeading(alert({ detectedAt: null }), '2026-11-27')).toBe('응급');
  });
});
