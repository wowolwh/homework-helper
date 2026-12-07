/** 与后端 `docs/Spec/T1.2-parent-homework-api.md` 第 3 节严格对齐的类型定义。 */

export type Role = 'parent' | 'kid'

export interface SessionInfo {
  authenticated: boolean
  role: Role | null
}

export type HomeworkType = 'daily' | 'weekly'

export type HomeworkStatus = 'pending' | 'waiting_confirm' | 'completed' | 'rework'

export type ParseStatus = 'pending' | 'parsed' | 'empty' | 'failed'

/** 媒体文件视图（上传接口与投喂响应）。 */
export interface MediaFile {
  id: number
  original_name: string
  mime_type: string
  file_size: number
  url: string
}

/** 作业条目内嵌配图，多一个展示顺序字段。 */
export interface HomeworkMedia extends MediaFile {
  display_order: number
}

export interface HomeworkItem {
  id: number
  submission_id: number | null
  subject: string
  content: string
  homework_type: HomeworkType
  assigned_date: string
  due_date: string
  status: HomeworkStatus
  sort_order: number
  kid_marked_at: string | null
  parent_confirmed_at: string | null
  created_at: string
  updated_at: string
  media_files: HomeworkMedia[]
}

export interface HomeworkList {
  date: string
  items: HomeworkItem[]
}

/** 孩子端看板的四态统计（`T2.1` 契约）。 */
export interface KidHomeworkSummary {
  total: number
  pending: number
  rework: number
  waiting_confirm: number
  completed: number
}

/** 孩子端有效作业列表；`latest_updated_at` 为 30 秒静默同步的增量锚点。 */
export interface KidHomeworkList {
  date: string
  latest_updated_at: string | null
  summary: KidHomeworkSummary
  items: HomeworkItem[]
}

/** 孩子端语音问答响应（`T3.1` 契约 `VoiceAskOut`）。 */
export interface VoiceAskResult {
  /** `false` 表示没听清（`question_text` 为空，后端已给出温和提示语） */
  recognized: boolean
  question_text: string
  answer_text: string
  /** 命中的作业条目 ID，用于卡片高亮与自动滚动定位 */
  matched_item_ids: number[]
  /** 回答语音地址；云端 TTS 失败时为 `null` */
  audio_url: string | null
  /** `true` 表示需前端用 `window.speechSynthesis` 本地朗读 */
  tts_fallback: boolean
}

/** 家长端近期未结历史日作业（`T2.1` 契约）。 */
export interface PendingHistoryList {
  days: number
  items: HomeworkItem[]
}

export interface RawSubmission {
  id: number
  raw_text: string | null
  parse_status: ParseStatus
  error_message: string | null
  created_at: string
}

export interface SubmissionResult {
  submission: RawSubmission
  media_files: MediaFile[]
  homework_items: HomeworkItem[]
}

export interface MediaUploadResult {
  items: MediaFile[]
}

export interface PairingInfo {
  token: string
  pairing_path: string
}

export interface HomeworkPayload {
  subject: string
  content: string
  homework_type: HomeworkType
  assigned_date?: string
  due_date?: string
  /** `null` 不修改配图；`[]` 表示清空；有值时按顺序重建。 */
  media_file_ids?: number[] | null
}

/** 原图查看层入参，只关心展示所需的最小字段集合。 */
export interface LightboxImage {
  id: number
  url: string
  original_name: string
}
