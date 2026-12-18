import { SymbolView } from 'expo-symbols';

/** 앱에서 쓰는 아이콘: iOS는 SF Symbols, Android·웹은 Material Symbols (expo-symbols, 새 의존성 없음) */
const NAMES = {
  home: ['house', 'home'],
  todos: ['checklist', 'checklist'],
  mic: ['mic.fill', 'mic'],
  report: ['doc.text', 'description'],
  person: ['person', 'person'],
  bell: ['bell', 'notifications'],
  settings: ['slider.horizontal.3', 'tune'],
  call: ['phone', 'call'],
  warning: ['exclamationmark.triangle', 'warning'],
  shield: ['exclamationmark.shield', 'shield'],
  replay: ['arrow.counterclockwise', 'replay'],
  chevron: ['chevron.right', 'chevron_right'],
  back: ['chevron.left', 'chevron_left'],
  close: ['xmark', 'close'],
  stop: ['stop.fill', 'stop'],
  pill: ['pills', 'medication'],
  check: ['checkmark', 'check'],
} as const;

export type IconName = keyof typeof NAMES;

/** 꾸밈용이라 화면 읽기 도구는 건너뜀 (뜻은 옆 글자가 전함) */
export function Icon({ name, size = 28, color }: { name: IconName; size?: number; color: string }) {
  const [ios, material] = NAMES[name];
  return (
    <SymbolView
      name={{ ios, android: material, web: material }}
      size={size}
      tintColor={color}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    />
  );
}
