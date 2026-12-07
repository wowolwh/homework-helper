<script setup lang="ts">
/**
 * PG-01 孩子端大麦克风语音问答区（80% 高卡通浓度）。
 *
 * 交互（低龄平板友好）：点一下开始说话 → 声波跳动 + 再点一下发送，
 * 带 15 秒最长自动停止保护；麦克风不可用/未授权时用快捷问题胶囊兜底，
 * 任何异常都只在气泡里温和提示，不影响浏览作业与打卡。
 */
import { computed, onBeforeUnmount, ref } from 'vue'

import { errorMessage } from '../api/http'
import { askKidVoice } from '../api/kid'
import type { VoiceAskResult } from '../api/types'
import { isPlaying, speakText, stopPlayback, toggleTts } from '../utils/speech'
import MascotStar from './MascotStar.vue'

const emit = defineEmits<{ answered: [result: VoiceAskResult] }>()

const MAX_RECORD_MS = 15_000
const MIN_AUDIO_BYTES = 800
/** 问答语音的全局播放标识（与卡片 `item-*`、大图 `lightbox` 互斥）。 */
const QA_KEY = 'qa-answer'
const MIC_HINT = '麦克风还没打开哦，请让爸爸妈妈点一下允许，或者直接点下面的小问题~'

const QUICK_QUESTIONS = ['今天语文作业是什么？', '我还有什么作业没写？', '今天一共有几项作业？']

type Stage = 'idle' | 'recording' | 'sending'

interface Bubble {
  question: string
  answer: string
  audioUrl: string | null
  ttsFallback: boolean
  recognized: boolean
  matchedCount: number
}

const stage = ref<Stage>('idle')
const hint = ref('')
const elapsed = ref(0)
const bubble = ref<Bubble | null>(null)

const busy = computed(() => stage.value === 'sending')
const speaking = computed(() => isPlaying(QA_KEY))

const mascotMood = computed<'happy' | 'thinking'>(() =>
  stage.value === 'sending' ? 'thinking' : 'happy',
)

const buttonLabel = computed(() => {
  if (stage.value === 'sending') return '小星仔正在帮你找作业…'
  if (stage.value === 'recording') return '说完啦，点我发送'
  return '问问小星仔'
})

// ---------------------------------------------------------------------------
// 录音
// ---------------------------------------------------------------------------
let recorder: MediaRecorder | null = null
let stream: MediaStream | null = null
let chunks: Blob[] = []
let maxTimer: ReturnType<typeof setTimeout> | null = null
let tickTimer: ReturnType<typeof setInterval> | null = null

function clearTimers(): void {
  if (maxTimer) {
    clearTimeout(maxTimer)
    maxTimer = null
  }
  if (tickTimer) {
    clearInterval(tickTimer)
    tickTimer = null
  }
}

function releaseStream(): void {
  if (!stream) return
  stream.getTracks().forEach((track) => track.stop())
  stream = null
}

/** 选择浏览器实际支持的录音容器（Chrome/Edge 为 webm，Safari 为 mp4）。 */
function pickMimeType(): string | undefined {
  if (typeof MediaRecorder === 'undefined') return undefined
  if (typeof MediaRecorder.isTypeSupported !== 'function') return undefined
  const candidates = [
    'audio/webm;codecs=opus',
    'audio/webm',
    'audio/mp4',
    'audio/ogg;codecs=opus',
    'audio/ogg',
  ]
  return candidates.find((type) => MediaRecorder.isTypeSupported(type))
}

function extensionFor(mime: string): string {
  if (mime.includes('mp4') || mime.includes('aac')) return 'm4a'
  if (mime.includes('ogg')) return 'ogg'
  if (mime.includes('wav')) return 'wav'
  return 'webm'
}

async function startRecording(): Promise<void> {
  if (stage.value !== 'idle') return
  hint.value = ''

  if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    hint.value = '这台平板好像没有麦克风哦，可以直接点下面的小问题试试~'
    return
  }

  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  } catch {
    // 用户拒绝授权 / 设备被占用 / 无可用麦克风：全部走视觉兜底
    hint.value = MIC_HINT
    return
  }

  chunks = []
  try {
    const mimeType = pickMimeType()
    recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
  } catch {
    releaseStream()
    hint.value = MIC_HINT
    return
  }

  recorder.ondataavailable = (event: BlobEvent) => {
    if (event.data && event.data.size > 0) chunks.push(event.data)
  }
  recorder.onstop = () => {
    recorder = null
  }

  try {
    recorder.start()
  } catch {
    releaseStream()
    hint.value = MIC_HINT
    return
  }

  stage.value = 'recording'
  elapsed.value = 0
  tickTimer = setInterval(() => {
    elapsed.value += 1
  }, 1000)
  // 15 秒保护：一年级孩子容易忘掉自己在录音
  maxTimer = setTimeout(() => {
    void finishRecording()
  }, MAX_RECORD_MS)
}

/** 停止录音并拿到音频 Blob（等 `onstop` 事件保证数据完整）。 */
function stopRecorder(): Promise<{ blob: Blob | null; mime: string }> {
  return new Promise((resolve) => {
    const active = recorder
    if (!active || active.state === 'inactive') {
      resolve({ blob: null, mime: 'audio/webm' })
      return
    }
    const mime = active.mimeType || 'audio/webm'
    active.onstop = () => {
      const blob = chunks.length > 0 ? new Blob(chunks, { type: mime }) : null
      chunks = []
      recorder = null
      resolve({ blob, mime })
    }
    try {
      active.stop()
    } catch {
      resolve({ blob: null, mime })
    }
  })
}

async function finishRecording(): Promise<void> {
  if (stage.value !== 'recording') return
  clearTimers()
  stage.value = 'sending'

  const { blob, mime } = await stopRecorder()
  releaseStream()

  if (!blob || blob.size < MIN_AUDIO_BYTES) {
    stage.value = 'idle'
    hint.value = '这次好像没听到声音呢，靠近平板再说一次吧~'
    return
  }

  await send({ audio: blob, audioFilename: `voice.${extensionFor(mime)}` })
}

async function onMicTap(): Promise<void> {
  if (stage.value === 'recording') {
    await finishRecording()
    return
  }
  if (stage.value === 'idle') await startRecording()
}

// ---------------------------------------------------------------------------
// 发送与结果呈现
// ---------------------------------------------------------------------------
function applyResult(result: VoiceAskResult): void {
  const matchedCount = result.matched_item_ids.length
  bubble.value = {
    question: result.question_text || '（小星仔没听清）',
    answer: result.answer_text,
    audioUrl: result.audio_url,
    ttsFallback: result.tts_fallback,
    recognized: result.recognized,
    matchedCount,
  }
  emit('answered', result)

  // 立即播报回答：有云端音频就播，`tts_fallback` / 无音频则本地朗读
  if (result.audio_url && !result.tts_fallback) {
    void toggleTts(QA_KEY, result.audio_url, result.answer_text)
  } else {
    speakText(QA_KEY, result.answer_text)
  }
}

async function send(payload: { audio?: Blob; audioFilename?: string; textQuestion?: string }): Promise<void> {
  stage.value = 'sending'
  hint.value = ''
  try {
    applyResult(await askKidVoice(payload))
  } catch (err) {
    hint.value = `刚才没问成功，再试一次吧（${errorMessage(err)}）`
  } finally {
    stage.value = 'idle'
    elapsed.value = 0
  }
}

function askQuick(question: string): void {
  if (stage.value !== 'idle') return
  void send({ textQuestion: question })
}

function replay(): void {
  const current = bubble.value
  if (!current) return
  if (current.audioUrl && !current.ttsFallback) {
    void toggleTts(QA_KEY, current.audioUrl, current.answer)
  } else {
    speakText(QA_KEY, current.answer)
  }
}

onBeforeUnmount(() => {
  clearTimers()
  if (recorder && recorder.state !== 'inactive') {
    try {
      recorder.stop()
    } catch {
      // 组件卸载时的清理失败无需提示
    }
  }
  recorder = null
  releaseStream()
  if (isPlaying(QA_KEY)) stopPlayback()
})
</script>

<template>
  <section
    class="relative mt-4 overflow-hidden rounded-[2rem] border-[3px] border-[#FDE3B8] bg-white/88 px-3.5 py-4 shadow-lift backdrop-blur-sm sm:px-5"
    aria-label="问问小星仔"
  >
    <!-- 背景糖果装饰 -->
    <span
      class="pointer-events-none absolute -right-10 -top-10 h-28 w-28 rounded-full bg-[#FFE1BF]/70"
      aria-hidden="true"
    />
    <span
      class="pointer-events-none absolute -bottom-8 left-10 h-16 w-16 rounded-full bg-[#E6F4FF]/80"
      aria-hidden="true"
    />

    <div class="relative flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-5">
      <!-- 小星仔 + 引导语 -->
      <div class="flex shrink-0 items-center gap-2.5 sm:w-[268px]">
        <MascotStar :mood="mascotMood" :size="58" class="sm:hidden" />
        <MascotStar :mood="mascotMood" :size="78" class="hidden sm:block" />
        <div class="min-w-0">
          <p class="text-sm font-extrabold leading-5 text-ink sm:text-[15px]">不知道怎么写？</p>
          <p class="mt-0.5 text-[11px] font-bold leading-4 text-ink-muted sm:text-xs">
            点一下说出来，再点一下发送
          </p>
        </div>
      </div>

      <!-- 超大 3D 果冻麦克风按钮 -->
      <button
        type="button"
        class="btn relative min-h-[76px] flex-1 select-none overflow-hidden rounded-[1.75rem] border-b-[8px] px-4 text-white transition-all duration-150 active:border-b-[4px] sm:min-h-[88px] sm:px-6"
        :class="
          stage === 'recording'
            ? 'voice-rec border-b-[#D6384E] bg-gradient-to-b from-[#FF7386] to-[#FF5C72]'
            : 'border-b-[#D95B16] bg-gradient-to-b from-[#FF9A45] to-[#FF8A2B] hover:from-[#FFA85C] hover:to-[#FF9440]'
        "
        :aria-disabled="busy"
        :aria-label="stage === 'recording' ? '停止录音并发送' : '点我开始说话'"
        @click="onMicTap"
      >
        <span
          v-if="stage === 'recording'"
          class="voice-ring pointer-events-none absolute inset-0 rounded-[1.75rem] border-[6px] border-white/45"
          aria-hidden="true"
        />

        <span class="relative flex flex-col items-center gap-0.5">
          <span class="flex flex-col items-center gap-1 sm:flex-row sm:gap-3">
            <!-- 声波 / 麦克风图标 -->
            <span v-if="stage === 'recording'" class="voice-wave flex h-8 items-end gap-1" aria-hidden="true">
              <span class="h-3 w-1.5 rounded-full bg-white" />
              <span class="h-6 w-1.5 rounded-full bg-white" />
              <span class="h-8 w-1.5 rounded-full bg-white" />
              <span class="h-5 w-1.5 rounded-full bg-white" />
              <span class="h-3 w-1.5 rounded-full bg-white" />
            </span>
            <span
              v-else-if="busy"
              class="h-7 w-7 animate-spin rounded-full border-[3px] border-white/40 border-t-white"
              aria-hidden="true"
            />
            <span v-else class="text-3xl leading-none sm:text-4xl" aria-hidden="true">🎤</span>

            <span class="text-lg font-extrabold leading-tight sm:text-2xl">{{ buttonLabel }}</span>
          </span>

          <span v-if="stage === 'recording'" class="block text-center text-[11px] font-bold text-white/85">
            已经说了 {{ elapsed }} 秒，最多 15 秒
          </span>
        </span>
      </button>
    </div>

    <!-- 快捷语音问题胶囊：识字少 / 没麦克风都能用 -->
    <div class="relative mt-3">
      <p class="text-[11px] font-extrabold text-ink-faint">也可以直接点小问题👇</p>
      <div class="mt-1.5 flex flex-wrap gap-2">
        <button
          v-for="question in QUICK_QUESTIONS"
          :key="question"
          type="button"
          class="quick-pill rounded-full border-2 border-[#FDE3B8] border-b-4 border-b-[#F5DDB6] bg-[#FFFDF8] px-3.5 py-2 text-xs font-extrabold text-ink-soft transition-all duration-100 hover:bg-[#FFF5E4] active:translate-y-[2px] active:border-b-2 disabled:opacity-50 sm:text-sm"
          :disabled="stage !== 'idle'"
          @click="askQuick(question)"
        >
          {{ question }}
        </button>
      </div>
    </div>

    <!-- 温和提示（麦克风未授权 / 太短 / 请求失败） -->
    <p
      v-if="hint"
      class="relative mt-2.5 flex items-start gap-2 rounded-2xl border-2 border-[#FFD3A6] bg-[#FFF4E8] px-3.5 py-2.5 text-xs font-bold leading-5 text-[#B44A12] sm:text-sm"
      role="status"
    >
      <span class="shrink-0 text-base" aria-hidden="true">💡</span>
      {{ hint }}
    </p>

    <!-- 小星仔问答气泡 -->
    <div
      v-if="bubble"
      class="relative mt-3 rounded-[1.5rem] border-[3px] border-[#FDE3B8] bg-[#FFFDF9] p-3.5 shadow-card sm:p-4"
    >
      <div class="flex items-start gap-2.5">
        <MascotStar :mood="bubble.recognized ? 'happy' : 'thinking'" :size="52" class="shrink-0" />
        <div class="min-w-0 flex-1">
          <p class="truncate text-[11px] font-bold text-ink-faint sm:text-xs">
            <span class="text-ink-muted">你问：</span>{{ bubble.question }}
          </p>
          <p class="mt-1 whitespace-pre-wrap text-base font-extrabold leading-7 text-ink sm:text-lg">
            {{ bubble.answer }}
          </p>

          <div class="mt-2 flex flex-wrap items-center gap-2">
            <button
              type="button"
              class="btn btn-sky rounded-full border-b-[5px] px-4 py-2 text-xs sm:text-sm"
              :aria-label="speaking ? '停止播报回答' : '再听一遍回答'"
              @click="replay"
            >
              <span class="text-base" aria-hidden="true">{{ speaking ? '⏹' : '🔊' }}</span>
              {{ speaking ? '停止' : '再听一遍' }}
            </button>
            <span
              v-if="bubble.matchedCount > 0"
              class="chip bg-[#FFF4E8] text-[#B44A12] ring-[#FFD3A6]"
            >
              <span aria-hidden="true">✨</span>
              已经在下面找到 {{ bubble.matchedCount }} 项啦
            </span>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 录音中的外圈呼吸脉冲 + 声波跳动（纯装饰，尊重减少动效偏好） */
.voice-ring {
  animation: voice-ring-pulse 1.4s ease-out infinite;
}

.voice-wave span {
  animation: voice-bar 0.9s ease-in-out infinite;
}

.voice-wave span:nth-child(2) {
  animation-delay: 0.12s;
}

.voice-wave span:nth-child(3) {
  animation-delay: 0.24s;
}

.voice-wave span:nth-child(4) {
  animation-delay: 0.36s;
}

.voice-wave span:nth-child(5) {
  animation-delay: 0.48s;
}

.quick-pill {
  line-height: 1.2;
}

@keyframes voice-ring-pulse {
  0% {
    opacity: 0.75;
    transform: scale(0.97);
  }
  70% {
    opacity: 0;
    transform: scale(1.04);
  }
  100% {
    opacity: 0;
    transform: scale(1.04);
  }
}

@keyframes voice-bar {
  0%,
  100% {
    transform: scaleY(0.45);
  }
  50% {
    transform: scaleY(1);
  }
}

@media (prefers-reduced-motion: reduce) {
  .voice-ring,
  .voice-wave span {
    animation: none;
  }
}
</style>
