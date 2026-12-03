import { reportSections } from '@/lib/guardianReport';

const full = {
  sections: {
    schedule: '오후에 치과에 다녀오셨고, 혈압약도 잘 챙겨 드셨어요.',
    health: '무릎이 조금 불편하다고 하셨어요.',
    mood: '손주 시험 이야기를 하시며 즐거워하셨어요.',
  },
  completedTodos: 2,
  moodLevel: 'good' as const,
};

it('일정 → 건강 → 기분 순서, 붙는 줄까지', () => {
  expect(reportSections(full)).toEqual([
    { key: 'schedule', title: '일정', lines: [full.sections.schedule, '끝낸 할 일 2개'] },
    { key: 'health', title: '건강', lines: [full.sections.health] },
    { key: 'mood', title: '기분', lines: [full.sections.mood, '하루 기분: 좋으셨어요'] },
  ]);
});

it('공유하지 않은 항목은 칸 자체가 없음 (제목도 안 그림)', () => {
  const onlyMood = { sections: { mood: full.sections.mood }, completedTodos: null, moodLevel: 'low' as const };
  expect(reportSections(onlyMood)).toEqual([
    { key: 'mood', title: '기분', lines: [full.sections.mood, '하루 기분: 조금 가라앉으셨어요'] },
  ]);
  expect(reportSections({ sections: {}, completedTodos: null, moodLevel: null })).toEqual([]);
});

it('끝낸 할 일 0개는 줄을 안 보임', () => {
  expect(reportSections({ ...full, completedTodos: 0 })[0].lines).toEqual([full.sections.schedule]);
});

it('문장이 없어도 붙는 줄만 있으면 칸을 그림', () => {
  expect(reportSections({ sections: {}, completedTodos: 3, moodLevel: 'normal' })).toEqual([
    { key: 'schedule', title: '일정', lines: ['끝낸 할 일 3개'] },
    { key: 'mood', title: '기분', lines: ['하루 기분: 평소 같으셨어요'] },
  ]);
});
