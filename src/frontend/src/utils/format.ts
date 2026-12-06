/** 状态、科目与作业类型的展示映射（Tailwind 类名保持字面量，便于构建期扫描）。 */

import type { HomeworkStatus, HomeworkType } from '../api/types'

export interface StatusMeta {
  label: string
  badge: string
  dot: string
}

const STATUS_META: Record<HomeworkStatus, StatusMeta> = {
  pending: {
    label: '未完成',
    badge: 'bg-amber-50 text-amber-700 ring-amber-200',
    dot: 'bg-amber-500',
  },
  waiting_confirm: {
    label: '待爸妈确认',
    badge: 'bg-sky-50 text-sky-700 ring-sky-200',
    dot: 'bg-sky-500',
  },
  completed: {
    label: '已完成',
    badge: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
    dot: 'bg-emerald-500',
  },
  rework: {
    label: '需重做',
    badge: 'bg-rose-50 text-rose-700 ring-rose-200',
    dot: 'bg-rose-500',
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

const SUBJECT_TONES: Record<string, string> = {
  语文: 'bg-rose-50 text-rose-600 ring-rose-100',
  数学: 'bg-sky-50 text-sky-600 ring-sky-100',
  英语: 'bg-violet-50 text-violet-600 ring-violet-100',
  体育: 'bg-amber-50 text-amber-600 ring-amber-100',
  美术: 'bg-pink-50 text-pink-600 ring-pink-100',
  科学: 'bg-teal-50 text-teal-600 ring-teal-100',
  音乐: 'bg-indigo-50 text-indigo-600 ring-indigo-100',
  其他: 'bg-slate-100 text-slate-600 ring-slate-200',
}

const SUBJECT_FALLBACK = [
  'bg-blue-50 text-blue-600 ring-blue-100',
  'bg-emerald-50 text-emerald-600 ring-emerald-100',
  'bg-orange-50 text-orange-600 ring-orange-100',
  'bg-cyan-50 text-cyan-600 ring-cyan-100',
]

/** 科目徽章配色：内置常用科目固定配色，自定义科目按名称哈希取色。 */
export function subjectTone(subject: string): string {
  const known = SUBJECT_TONES[subject.trim()]
  if (known) return known
  let hash = 0
  for (const char of subject) hash = (hash + char.codePointAt(0)!) % 997
  return SUBJECT_FALLBACK[hash % SUBJECT_FALLBACK.length]!
}
