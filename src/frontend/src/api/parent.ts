/** 家长端接口调用集合（严格对应 T1.1 / T1.2 契约，不额外扩展后端）。 */

import { deleteJson, getJson, postForm, postJson, putJson } from './http'
import type {
  HomeworkItem,
  HomeworkList,
  HomeworkPayload,
  MediaUploadResult,
  PairingInfo,
  PendingHistoryList,
  SessionInfo,
  SubmissionResult,
} from './types'

export function fetchSession(): Promise<SessionInfo> {
  return getJson<SessionInfo>('/auth/me')
}

/** 家长口令登录：成功后后端种入 30 天 `hh_session` Cookie。 */
export function loginAsParent(password: string): Promise<{ authenticated: boolean; role: string }> {
  return postJson('/auth/parent/login', { password })
}

export function logoutParent(): Promise<{ authenticated: boolean }> {
  return postJson('/auth/parent/logout')
}

export function fetchKidPairing(): Promise<PairingInfo> {
  return getJson<PairingInfo>('/parent/kid-pairing')
}

export function fetchHomeworks(date: string): Promise<HomeworkList> {
  return getJson<HomeworkList>(`/parent/homeworks?date=${encodeURIComponent(date)}`)
}

/** 图文投喂：文字可选 + 多图可选，后端同步完成 AI 解析与入库。 */
export function createSubmission(rawText: string, files: File[]): Promise<SubmissionResult> {
  const form = new FormData()
  const text = rawText.trim()
  if (text) form.append('raw_text', text)
  files.forEach((file) => form.append('files', file, file.name || 'paste.png'))
  return postForm<SubmissionResult>('/parent/submissions', form)
}

/** 重试解析：沿用该批次已落盘的图片，可用最新文本覆盖原文。 */
export function retrySubmission(submissionId: number, rawText: string): Promise<SubmissionResult> {
  const form = new FormData()
  form.append('raw_text', rawText)
  return postForm<SubmissionResult>(`/parent/submissions/${submissionId}/retry`, form)
}

export function uploadMedia(files: File[]): Promise<MediaUploadResult> {
  const form = new FormData()
  files.forEach((file) => form.append('files', file, file.name || 'upload.png'))
  return postForm<MediaUploadResult>('/parent/media/upload', form)
}

export function createHomework(payload: HomeworkPayload): Promise<HomeworkItem> {
  return postJson<HomeworkItem>('/parent/homeworks', payload)
}

export function updateHomework(itemId: number, payload: HomeworkPayload): Promise<HomeworkItem> {
  return putJson<HomeworkItem>(`/parent/homeworks/${itemId}`, payload)
}

export function deleteHomework(itemId: number): Promise<{ deleted: boolean; id: number }> {
  return deleteJson<{ deleted: boolean; id: number }>(`/parent/homeworks/${itemId}`)
}

/** 家长确认完成：任意状态 → `completed`。 */
export function confirmHomework(itemId: number): Promise<HomeworkItem> {
  return postJson<HomeworkItem>(`/parent/homeworks/${itemId}/confirm`)
}

/** 家长退回重做：任意状态 → `rework` 并清空孩子打卡时间。 */
export function reworkHomework(itemId: number): Promise<HomeworkItem> {
  return postJson<HomeworkItem>(`/parent/homeworks/${itemId}/rework`)
}

/** 过去 N 天未最终确认的历史日作业（`waiting_confirm` 置顶）。 */
export function fetchPendingHistory(days = 7): Promise<PendingHistoryList> {
  return getJson<PendingHistoryList>(`/parent/homeworks/pending-history?days=${days}`)
}
