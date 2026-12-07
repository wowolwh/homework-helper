/**
 * 统一音频播放管理器（互斥播放 / 停止 / 重播）与离线降级朗读。
 *
 * 设计要点（对应 `docs/Spec/T3.2-kid-voice-ui.md` 3.1）：
 * 1. 全局唯一 `playingKey`：任何时刻只允许一条音频在播，点新音源自动停掉上一条；
 * 2. 点读走 `GET /api/kid/homeworks/{id}/tts` 拉音频流 → ObjectURL → `<audio>` 播放，
 *    播完自动释放并复位状态；
 * 3. 后端 `503`（含 `fallback_text`）、网络失败、空流或 `<audio>.play()` 被拒时，
 *    无缝降级到 `window.speechSynthesis`（`zh-CN` / 语速 `0.95`）朗读兜底文本；
 * 4. 再次点击同一 `key` 立即停止（停止/重播语义由此天然成立）。
 *
 * 依赖边界：只读浏览器原生 API，不感知后端业务，任何异常都不抛出——语音永远不该
 * 阻断孩子浏览作业与打卡。
 */

import { ref } from 'vue'

/** 当前正在播放的音频标识，如 `item-12` / `qa-answer` / `lightbox`。 */
export const playingKey = ref<string | null>(null)

const FALLBACK_LANG = 'zh-CN'
const FALLBACK_RATE = 0.95

/** 递增序号：任何一次新的播放/停止都会让旧异步流程失效，避免竞态错乱。 */
let seq = 0
let audioEl: HTMLAudioElement | null = null
let objectUrl: string | null = null
let utterance: SpeechSynthesisUtterance | null = null

function hasSynthesis(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window
}

/** 浏览器是否具备本地朗读能力（供 UI 决定是否展示降级提示）。 */
export function canSpeakFallback(): boolean {
  return hasSynthesis() && typeof SpeechSynthesisUtterance !== 'undefined'
}

function ensureAudio(): HTMLAudioElement {
  if (!audioEl) {
    audioEl = new Audio()
    audioEl.preload = 'auto'
    audioEl.setAttribute('playsinline', '')
  }
  return audioEl
}

/** 释放 `<audio>` 与 ObjectURL（先摘掉回调，避免清理本身触发 error 再进降级）。 */
function releaseAudio(): void {
  const el = audioEl
  if (el) {
    el.onended = null
    el.onerror = null
    try {
      el.pause()
      el.removeAttribute('src')
    } catch {
      // 忽略：部分浏览器在未加载时清理会抛错，不影响后续播放
    }
  }
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl)
    objectUrl = null
  }
}

function cancelSynthesis(): void {
  if (!hasSynthesis()) return
  if (utterance) {
    utterance.onend = null
    utterance.onerror = null
    utterance = null
  }
  try {
    window.speechSynthesis.cancel()
  } catch {
    // 忽略：cancel 在无队列时是安全的，个别内核会抛异常
  }
}

/** 停止一切正在播放的音频（卡片、问答、大图点读共用）。 */
export function stopPlayback(): void {
  seq += 1
  releaseAudio()
  cancelSynthesis()
  playingKey.value = null
}

/** 判断某个音源当前是否正在播放（用于按钮“读给我听 / 停止”切换）。 */
export function isPlaying(key: string): boolean {
  return playingKey.value === key
}

/** 本地朗读兜底：`mySeq` 与全局序号一致才允许改写播放状态。 */
function speakLocally(key: string, mySeq: number, text: string): void {
  const cleaned = (text || '').trim()
  if (!cleaned || !canSpeakFallback()) {
    if (seq === mySeq) playingKey.value = null
    return
  }
  try {
    cancelSynthesis()
    const next = new SpeechSynthesisUtterance(cleaned)
    next.lang = FALLBACK_LANG
    next.rate = FALLBACK_RATE
    next.onend = () => {
      if (seq !== mySeq) return
      playingKey.value = null
      utterance = null
    }
    next.onerror = () => {
      if (seq !== mySeq) return
      playingKey.value = null
      utterance = null
    }
    utterance = next
    playingKey.value = key
    window.speechSynthesis.speak(next)
  } catch {
    if (seq === mySeq) playingKey.value = null
  }
}

/** 把二进制音频塞进 `<audio>` 播放；失败（解码/自动播放拦截）走本地朗读。 */
async function playBlob(key: string, mySeq: number, blob: Blob, fallbackText: string): Promise<void> {
  const el = ensureAudio()
  objectUrl = URL.createObjectURL(blob)
  el.onended = () => {
    if (seq !== mySeq) return
    playingKey.value = null
    releaseAudio()
  }
  el.onerror = () => {
    if (seq !== mySeq) return
    releaseAudio()
    speakLocally(key, mySeq, fallbackText)
  }
  el.src = objectUrl
  try {
    await el.play()
  } catch {
    if (seq !== mySeq) return
    releaseAudio()
    speakLocally(key, mySeq, fallbackText)
  }
}

/**
 * 播放（或停止）一条 TTS 音频。
 *
 * @param key          音源唯一标识（同一 key 再次调用即停止）
 * @param url          音频流地址；为空则直接走本地朗读
 * @param fallbackText 云端失败时用浏览器朗读的兜底文本
 */
export async function toggleTts(
  key: string,
  url: string | null | undefined,
  fallbackText: string,
): Promise<void> {
  if (playingKey.value === key) {
    stopPlayback()
    return
  }

  stopPlayback()
  const mySeq = seq

  if (!url) {
    speakLocally(key, mySeq, fallbackText)
    return
  }

  playingKey.value = key
  try {
    const response = await fetch(url, { credentials: 'include' })
    if (seq !== mySeq) return

    // 后端 TTS 不可用：503 + `fallback_text`，直接改用本地朗读
    if (response.status === 503) {
      let serverText = ''
      try {
        const payload = (await response.json()) as { fallback_text?: unknown } | null
        if (payload && typeof payload.fallback_text === 'string') serverText = payload.fallback_text
      } catch {
        serverText = ''
      }
      if (seq !== mySeq) return
      speakLocally(key, mySeq, serverText || fallbackText)
      return
    }

    if (!response.ok) {
      speakLocally(key, mySeq, fallbackText)
      return
    }

    const blob = await response.blob()
    if (seq !== mySeq) return
    if (blob.size === 0) {
      speakLocally(key, mySeq, fallbackText)
      return
    }

    await playBlob(key, mySeq, blob, fallbackText)
  } catch {
    if (seq !== mySeq) return
    // 网络异常 / 跨域失败 / 解析失败：一律降级，不打扰孩子
    speakLocally(key, mySeq, fallbackText)
  }
}

/** 不走云端、直接用浏览器朗读（问答接口未给音频时使用）。同一 key 再次调用即停止。 */
export function speakText(key: string, text: string): void {
  if (playingKey.value === key) {
    stopPlayback()
    return
  }
  stopPlayback()
  speakLocally(key, seq, text)
}
