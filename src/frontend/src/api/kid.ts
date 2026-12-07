/** 孩子端接口调用集合（严格对应 T2.1 契约）。 */

import { getJson, postForm, postJson } from './http'
import type { HomeworkItem, KidHomeworkList, VoiceAskResult } from './types'

/** 平板首次配对：Token 校验通过后由后端种入 365 天 `hh_session`(kid) Cookie。 */
export function activateKid(token: string): Promise<{ authenticated: boolean; role: string }> {
  return postJson('/auth/kid/activate', { token })
}

/** 今日有效作业看板（含四态统计与 `latest_updated_at` 轮询锚点）。 */
export function fetchKidHomeworks(): Promise<KidHomeworkList> {
  return getJson<KidHomeworkList>('/kid/homeworks')
}

/** 孩子点“我做完啦”：`pending` / `rework` → `waiting_confirm`。 */
export function markHomeworkDone(itemId: number): Promise<HomeworkItem> {
  return postJson<HomeworkItem>(`/kid/homeworks/${itemId}/mark-done`)
}

/** 孩子误点撤回：`waiting_confirm` → `pending`。 */
export function unmarkHomework(itemId: number): Promise<HomeworkItem> {
  return postJson<HomeworkItem>(`/kid/homeworks/${itemId}/unmark`)
}

/** 单条作业点读音频流地址（`FN-005`，后端带内容哈希缓存与 `X-TTS-Cache` 头）。 */
export function homeworkTtsUrl(itemId: number): string {
  return `/api/kid/homeworks/${itemId}/tts`
}

export interface VoiceAskPayload {
  /** 录音片段；与 `textQuestion` 二选一 */
  audio?: Blob
  audioFilename?: string
  /** 文本提问（快捷问题胶囊走同一问答链路） */
  textQuestion?: string
  /** 仅 `AI_PROVIDER=mock` 生效的调试转写 */
  mockTranscript?: string
}

/** 自然语音问答（`FN-006`）：录音或文本 → 口语回答 + 命中作业 + 回答语音。 */
export function askKidVoice(payload: VoiceAskPayload): Promise<VoiceAskResult> {
  const form = new FormData()
  if (payload.audio) form.append('audio', payload.audio, payload.audioFilename || 'voice.webm')
  const question = payload.textQuestion?.trim()
  if (question) form.append('text_question', question)
  const transcript = payload.mockTranscript?.trim()
  if (transcript) form.append('mock_transcript', transcript)
  return postForm<VoiceAskResult>('/kid/voice/ask', form)
}
