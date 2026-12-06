/** 状态、科目与作业类型的展示映射（Tailwind 类名保持字面量，便于构建期扫描）。 */
/** 配色严格对齐 docs/facts/ui-design.md 的糖果贴纸与四态暖色规范。 */

import type { HomeworkStatus, HomeworkType } from '../api/types'

export interface StatusMeta {
  label: string
  badge: string
  dot: string
  accent: string
  surface: string
}

const STATUS_META: Record<HomeworkStatus, StatusMeta> = {
  pending: {
    label: '未完成',
    badge: 'bg-[#FFF3D6] text-[#C76B00] ring-[#F6D49B]',
    dot: 'bg-[#F5A524]',
    accent: 'text-[#C76B00]',
    surface: 'bg-[#FFF6E4]',
  },
  waiting_confirm: {
    label: '待爸妈确认',
    badge: 'bg-[#E3F2FF] text-[#1B74D4] ring-[#B6DFFF]',
    dot: 'bg-planet-500',
    accent: 'text-[#1B74D4]',
    surface: 'bg-[#EDF7FF]',
  },
  completed: {
    label: '已完成',
    badge: 'bg-[#E3F9EA] text-[#1E9448] ring-[#B4EBC6]',
    dot: 'bg-mint-500',
    accent: 'text-[#1E9448]',
    surface: 'bg-[#ECFBF1]',
  },
  rework: {
    label: '需重做',
    badge: 'bg-[#FFE8EC] text-[#D93850] ring-[#FFC7D1]',
    dot: 'bg-berry-500',
    accent: 'text-[#D93850]',
    surface: 'bg-[#FFEFF3]',
  },
}

export function statusMeta(status: HomeworkStatus): StatusMeta {
  return STATUS_META[status] ?? STATUS_META.pending
}

/** `PG-03` 进度看板的固定顺序。 */
export const STATUS_ORDER: HomeworkStatus[] = ['pending', 'waiting_confirm', 'completed', 'rework']

export function typeLabel(type: HomeworkType): string {
  return type === 'weekly' ? '周作业' : '今日作业'
}

export const QUICK_SUBJECTS = ['语文', '数学', '英语', '体育', '美术', '科学'] as const

/** 科目贴纸配色：键名同时供 SubjectBadge 选择内联卡通图标。 */
export type SubjectKey = 'chinese' | 'math' | 'english' | 'sport' | 'art' | 'science' | 'music' | 'other'

export interface SubjectTheme {
  key: SubjectKey
  bg: string
  text: string
  ring: string
  /** 选中态（用于 PG-04 科目快捷选择） */
  active: string
}

const SUBJECT_THEMES: Record<SubjectKey, SubjectTheme> = {
  chinese: { key: 'chinese', bg: 'bg-[#FFE8EC]', text: 'text-[#E04560]', ring: 'ring-[#F7C3CC]', active: 'bg-[#FFD9E1] text-[#C9324A] ring-[#E04560]' },
  math: { key: 'math', bg: 'bg-[#E5F3FF]', text: 'text-[#1D7CE0]', ring: 'ring-[#B6DFFF]', active: 'bg-[#CFE8FF] text-[#1668B4] ring-[#1D7CE0]' },
  english: { key: 'english', bg: 'bg-[#FFF4CC]', text: 'text-[#C77B00]', ring: 'ring-[#F5DF9B]', active: 'bg-[#FFEBA8] text-[#A56500] ring-[#C77B00]' },
  sport: { key: 'sport', bg: 'bg-[#E3FAEF]', text: 'text-[#159957]', ring: 'ring-[#B4EBCF]', active: 'bg-[#CCF6E1] text-[#0F7C46] ring-[#159957]' },
  art: { key: 'art', bg: 'bg-[#F2E9FF]', text: 'text-[#7C4DFF]', ring: 'ring-[#DCCBFF]', active: 'bg-[#E6D8FF] text-[#6535E0] ring-[#7C4DFF]' },
  science: { key: 'science', bg: 'bg-[#E8FBFF]', text: 'text-[#0B8FA6]', ring: 'ring-[#B6ECF5]', active: 'bg-[#D2F5FC] text-[#087687] ring-[#0B8FA6]' },
  music: { key: 'music', bg: 'bg-[#FFEDE1]', text: 'text-[#D4621A]', ring: 'ring-[#F8D1B6]', active: 'bg-[#FFDFC9] text-[#B04F10] ring-[#D4621A]' },
  other: { key: 'other', bg: 'bg-[#FFF6E4]', text: 'text-[#B4762C]', ring: 'ring-[#F3DFBE]', active: 'bg-[#FFEACB] text-[#96601F] ring-[#B4762C]' },
}

const SUBJECT_KEY: Record<string, SubjectKey> = {
  语文: 'chinese',
  数学: 'math',
  英语: 'english',
  体育: 'sport',
  美术: 'art',
  科学: 'science',
  音乐: 'music',
  其他: 'other',
}

const FALLBACK_KEYS: SubjectKey[] = ['math', 'sport', 'music', 'science']

/** 科目 → 贴纸主题：内置科目固定配色，自定义科目按名称哈希取色。 */
export function subjectTheme(subject: string): SubjectTheme {
  const known = SUBJECT_KEY[subject.trim()]
  if (known) return SUBJECT_THEMES[known]
  let hash = 0
  for (const char of subject) hash = (hash + char.codePointAt(0)!) % 997
  return SUBJECT_THEMES[FALLBACK_KEYS[hash % FALLBACK_KEYS.length]!]
}

/** 科目徽章配色（内联 chip 用）。 */
export function subjectTone(subject: string): string {
  const theme = subjectTheme(subject)
  return `${theme.bg} ${theme.text} ${theme.ring}`
}
