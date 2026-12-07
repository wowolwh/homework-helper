<script setup lang="ts">
/**
 * PG-02 原图 / 附件全屏查看层（可复用组件）。
 *
 * 孩子端（M2）与家长端共用：只依赖 `{id, url, original_name}` 这一最小结构，
 * 因此对 `MediaFile` / `HomeworkMedia` 均可直接传入。
 * 交互：全屏遮罩、放大/缩小、多图左右切换、超大关闭按钮，并支持 ESC / ←→ / +- 快捷键。
 * T3.2：可选传入 `ttsUrl` / `speakText` 时在底部工具栏显示“🔊 再听一遍”点读按钮；
 *        家长端不传则完全不渲染，保持零破坏兼容。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { LightboxImage } from '../api/types'
import { isPlaying, stopPlayback, toggleTts } from '../utils/speech'
import AppIcon from './AppIcon.vue'

const props = withDefaults(
  defineProps<{
    images: LightboxImage[]
    initialIndex?: number
    caption?: string
    /** 单条点读音频地址（如 `/api/kid/homeworks/12/tts`） */
    ttsUrl?: string
    /** 云端 TTS 不可用时的本地朗读兜底文本 */
    speakText?: string
  }>(),
  { initialIndex: 0, caption: '', ttsUrl: '', speakText: '' },
)

const emit = defineEmits<{ close: [] }>()

/** 大图点读的全局播放标识（与卡片 `item-*`、问答 `qa-answer` 互斥）。 */
const SPEAK_KEY = 'lightbox'

const MIN_SCALE = 1
const MAX_SCALE = 4
const SCALE_STEP = 0.5

const total = computed(() => props.images.length)
const hasMultiple = computed(() => total.value > 1)

function clampIndex(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.min(Math.max(0, Math.trunc(value)), Math.max(0, props.images.length - 1))
}

const index = ref(clampIndex(props.initialIndex))
const scale = ref(1)
const offsetX = ref(0)
const offsetY = ref(0)
const dragging = ref(false)
const loaded = ref(false)

const current = computed<LightboxImage | null>(() => props.images[index.value] ?? null)
const zoomed = computed(() => scale.value > MIN_SCALE)
/** 是否提供点读能力（孩子端传参才出现按钮） */
const canSpeak = computed(() => Boolean(props.ttsUrl || props.speakText))
const speaking = computed(() => isPlaying(SPEAK_KEY))

function toggleSpeak(): void {
  void toggleTts(SPEAK_KEY, props.ttsUrl, props.speakText)
}

watch(total, (next) => {
  if (index.value > next - 1) index.value = Math.max(0, next - 1)
})

watch(index, () => {
  loaded.value = false
  resetZoom()
})

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

function resetZoom(): void {
  scale.value = MIN_SCALE
  offsetX.value = 0
  offsetY.value = 0
}

function applyScale(next: number): void {
  scale.value = clamp(Number(next.toFixed(2)), MIN_SCALE, MAX_SCALE)
  if (scale.value === MIN_SCALE) {
    offsetX.value = 0
    offsetY.value = 0
  }
}

function zoomIn(): void {
  applyScale(scale.value + SCALE_STEP)
}

function zoomOut(): void {
  applyScale(scale.value - SCALE_STEP)
}

function go(step: number): void {
  if (!hasMultiple.value) return
  index.value = (index.value + step + total.value) % total.value
}

let dragStart = { x: 0, y: 0, offsetX: 0, offsetY: 0 }

function onPointerDown(event: PointerEvent): void {
  if (!zoomed.value) return
  dragging.value = true
  dragStart = {
    x: event.clientX,
    y: event.clientY,
    offsetX: offsetX.value,
    offsetY: offsetY.value,
  }
  const target = event.currentTarget as HTMLElement | null
  target?.setPointerCapture?.(event.pointerId)
}

function onPointerMove(event: PointerEvent): void {
  if (!dragging.value) return
  const limit = 260 * scale.value
  offsetX.value = clamp(dragStart.offsetX + (event.clientX - dragStart.x), -limit, limit)
  offsetY.value = clamp(dragStart.offsetY + (event.clientY - dragStart.y), -limit, limit)
}

function onPointerUp(): void {
  dragging.value = false
}

function onKeydown(event: KeyboardEvent): void {
  switch (event.key) {
    case 'Escape':
      event.preventDefault()
      emit('close')
      break
    case 'ArrowLeft':
      event.preventDefault()
      go(-1)
      break
    case 'ArrowRight':
      event.preventDefault()
      go(1)
      break
    case '+':
    case '=':
      event.preventDefault()
      zoomIn()
      break
    case '-':
    case '_':
      event.preventDefault()
      zoomOut()
      break
    case '0':
      event.preventDefault()
      resetZoom()
      break
    default:
      break
  }
}

const previousOverflow = document.body.style.overflow

onMounted(() => {
  document.body.style.overflow = 'hidden'
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  document.body.style.overflow = previousOverflow
  window.removeEventListener('keydown', onKeydown)
  // 关闭大图时收掉本层的点读音频，避免退出后仍在响
  if (isPlaying(SPEAK_KEY)) stopPlayback()
})
</script>

<template>
  <Teleport to="body">
    <div
      class="fixed inset-0 z-[60] flex flex-col bg-slate-950/95"
      role="dialog"
      aria-modal="true"
      aria-label="原图查看"
    >
      <header class="flex items-start justify-between gap-3 px-4 py-3 sm:px-6">
        <div class="min-w-0 pt-1">
          <p class="truncate text-sm font-medium text-white/85">
            {{ caption || '原图查看' }}
          </p>
          <p v-if="hasMultiple" class="mt-0.5 text-xs tabular-nums text-white/50">
            第 {{ index + 1 }} / {{ total }} 张
          </p>
        </div>
        <button
          type="button"
          class="btn shrink-0 bg-white/10 px-5 py-3 text-base font-semibold text-white ring-1 ring-inset ring-white/25 hover:bg-white/20 active:bg-white/25"
          aria-label="关闭原图查看"
          @click="emit('close')"
        >
          <AppIcon name="close" :size="22" :stroke-width="2.2" />
          关闭
        </button>
      </header>

      <div
        class="relative flex min-h-0 flex-1 items-center justify-center overflow-hidden px-2 select-none sm:px-16"
        style="touch-action: none"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerUp"
      >
        <button
          v-if="hasMultiple"
          type="button"
          class="absolute left-1 top-1/2 z-10 -translate-y-1/2 rounded-full bg-white/10 p-3 text-white ring-1 ring-inset ring-white/20 transition hover:bg-white/20 sm:left-3"
          aria-label="上一张"
          @click.stop="go(-1)"
        >
          <AppIcon name="chevron-left" :size="26" />
        </button>

        <img
          v-if="current"
          :key="current.id"
          :src="current.url"
          :alt="current.original_name || '作业原图'"
          class="max-h-full max-w-full rounded-lg object-contain shadow-2xl"
          :class="[
            dragging ? 'cursor-grabbing' : zoomed ? 'cursor-grab' : 'cursor-default',
            dragging ? '' : 'transition-transform duration-150 ease-out',
          ]"
          :style="{ transform: `translate3d(${offsetX}px, ${offsetY}px, 0) scale(${scale})` }"
          draggable="false"
          @load="loaded = true"
          @error="loaded = true"
        />

        <div v-else class="text-sm text-white/60">暂无可查看的图片</div>

        <div v-if="!loaded && current" class="pointer-events-none absolute inset-0 flex items-center justify-center">
          <span class="h-8 w-8 animate-spin rounded-full border-2 border-white/30 border-t-white" />
        </div>

        <button
          v-if="hasMultiple"
          type="button"
          class="absolute right-1 top-1/2 z-10 -translate-y-1/2 rounded-full bg-white/10 p-3 text-white ring-1 ring-inset ring-white/20 transition hover:bg-white/20 sm:right-3"
          aria-label="下一张"
          @click.stop="go(1)"
        >
          <AppIcon name="chevron-right" :size="26" />
        </button>
      </div>

      <footer class="safe-bottom flex flex-col gap-3 px-4 py-3 sm:px-6">
        <div class="flex items-center justify-center gap-2">
          <button
            type="button"
            class="rounded-xl bg-white/10 p-2.5 text-white ring-1 ring-inset ring-white/20 transition hover:bg-white/20 disabled:opacity-40"
            aria-label="缩小"
            :disabled="scale <= MIN_SCALE"
            @click="zoomOut"
          >
            <AppIcon name="zoom-out" :size="20" />
          </button>
          <button
            type="button"
            class="min-w-[74px] rounded-xl bg-white/10 px-3 py-2 text-sm font-medium tabular-nums text-white ring-1 ring-inset ring-white/20 transition hover:bg-white/20"
            aria-label="恢复原始大小"
            @click="resetZoom"
          >
            {{ Math.round(scale * 100) }}%
          </button>
          <button
            type="button"
            class="rounded-xl bg-white/10 p-2.5 text-white ring-1 ring-inset ring-white/20 transition hover:bg-white/20 disabled:opacity-40"
            aria-label="放大"
            :disabled="scale >= MAX_SCALE"
            @click="zoomIn"
          >
            <AppIcon name="zoom-in" :size="20" />
          </button>

          <!-- 孩子端单条点读：家长端不传 ttsUrl/speakText 时不渲染（零破坏兼容） -->
          <button
            v-if="canSpeak"
            type="button"
            class="btn btn-sky ml-1 rounded-full border-b-[5px] px-4 py-2 text-sm font-extrabold"
            :aria-label="speaking ? '停止朗读' : '再听一遍作业内容'"
            @click="toggleSpeak"
          >
            <span class="text-base" aria-hidden="true">{{ speaking ? '⏹' : '🔊' }}</span>
            {{ speaking ? '停止' : '再听一遍' }}
          </button>
        </div>

        <div v-if="hasMultiple" class="no-scrollbar flex gap-2 overflow-x-auto pb-1 sm:justify-center">
          <button
            v-for="(image, thumbIndex) in images"
            :key="image.id"
            type="button"
            class="h-14 w-14 shrink-0 overflow-hidden rounded-lg ring-2 transition"
            :class="thumbIndex === index ? 'ring-white' : 'ring-transparent opacity-60 hover:opacity-100'"
            :aria-label="`查看第 ${thumbIndex + 1} 张`"
            @click="index = thumbIndex"
          >
            <img :src="image.url" :alt="image.original_name" class="h-full w-full object-cover" loading="lazy" />
          </button>
        </div>

        <p class="text-center text-xs text-white/40">ESC 关闭 · ← → 切换 · + - 缩放</p>
      </footer>
    </div>
  </Teleport>
</template>
