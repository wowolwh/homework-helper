<script setup lang="ts">
/**
 * PG-01 孩子作业互动主页（数感星球 × 希沃平板 80% 高卡通浓度）。
 *
 * 职责：平板首次配对 Token 激活、今日作业大卡片浏览、PG-02 原图全屏查看、
 *      3D 果冻“我做完啦”打卡与误点撤回、30 秒静默同步 + 焦点刷新，
 *      以及 T3.2 的“🔊 读给我听”单条点读与大麦克风语音问答（命中卡片高亮定位）。
 * 红线：本页不渲染任何跳往 /parent 的入口，也不渲染编辑/删除/家长确认按钮。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError, errorMessage } from '../api/http'
import {
  activateKid,
  fetchKidHomeworks,
  homeworkTtsUrl,
  markHomeworkDone,
  unmarkHomework,
} from '../api/kid'
import type {
  HomeworkItem,
  HomeworkStatus,
  LightboxImage,
  MediaFile,
  VoiceAskResult,
} from '../api/types'
import AppIcon from '../components/AppIcon.vue'
import ImageLightbox from '../components/ImageLightbox.vue'
import MascotStar from '../components/MascotStar.vue'
import SubjectBadge from '../components/SubjectBadge.vue'
import VoiceRecorderBar from '../components/VoiceRecorderBar.vue'
import { toast } from '../composables/useToast'
import { session } from '../stores/session'
import { monthDayLabel, weekdayLabel } from '../utils/date'
import { typeLabel } from '../utils/format'
import { isPlaying, stopPlayback, toggleTts } from '../utils/speech'

const SYNC_INTERVAL_MS = 30_000
/** 语音问答命中卡片的橙框高亮持续时长（下次提问会立即覆盖）。 */
const HIGHLIGHT_MS = 8_000

type Phase = 'activating' | 'activate-failed' | 'unpaired' | 'ready'

/** PG-02 入参：图片集合 + 该条作业的点读参数（同一条作业的多图共用一份朗读文本）。 */
interface LightboxState {
  images: LightboxImage[]
  index: number
  caption: string
  ttsUrl: string
  speakText: string
}

interface StatusStyle {
  /** 卡片描边（比状态底色深一档，强化卡通描边感） */
  border: string
  banner: string
  label: string
  icon: 'clock' | 'check' | 'alert' | 'sparkles'
}

const STATUS_STYLE: Record<HomeworkStatus, StatusStyle> = {
  pending: {
    border: 'border-[#FBDDA4]',
    banner: 'bg-[#FFF3D6] text-[#B46100]',
    label: '还没做完，加油哦',
    icon: 'clock',
  },
  rework: {
    border: 'border-[#FFC7D1]',
    banner: 'bg-[#FFE8EC] text-[#C92E46]',
    label: '爸妈让你再检查一下哦',
    icon: 'alert',
  },
  waiting_confirm: {
    border: 'border-[#B6DFFF]',
    banner: 'bg-[#E3F2FF] text-[#1568C0]',
    label: '已提交，等爸妈检查',
    icon: 'clock',
  },
  completed: {
    border: 'border-[#B4EBC6]',
    banner: 'bg-[#E3F9EA] text-[#14793B]',
    label: '太棒啦，已通过 ✅',
    icon: 'check',
  },
}

const route = useRoute()
const router = useRouter()

const phase = ref<Phase>('activating')
const items = ref<HomeworkItem[]>([])
const listDate = ref('')
const activateError = ref('')
const refreshing = ref(false)
const busyId = ref<number | null>(null)
const syncedAt = ref<Date | null>(null)
const lightbox = ref<LightboxState | null>(null)
/** 语音问答命中的作业卡片（阳光橙高亮 + 自动滚动定位）。 */
const highlightIds = ref<number[]>([])

/** 轮询增量锚点：后端 `latest_updated_at` 不变就跳过渲染，避免列表闪烁。 */
let stamp: string | null = null
let timer: ReturnType<typeof setInterval> | null = null
let highlightTimer: ReturnType<typeof setTimeout> | null = null

const dateLabel = computed(() => {
  const value = listDate.value
  return value ? `${monthDayLabel(value)} ${weekdayLabel(value)}` : ''
})

const waitingCount = computed(() => items.value.filter((item) => item.status === 'waiting_confirm').length)
const total = computed(() => items.value.length)
/** 孩子视角的“还剩多少要做”：pending / rework 才是没写完的。 */
const remainingCount = computed(
  () => items.value.filter((item) => item.status === 'pending' || item.status === 'rework').length,
)
/** 孩子视角的“已做完”：已打卡（待确认）与已通过都算做完。 */
const finishedCount = computed(() => total.value - remainingCount.value)
const allDone = computed(() => total.value > 0 && remainingCount.value === 0)

const mascotMood = computed<'happy' | 'cheer' | 'sleepy'>(() => {
  if (total.value === 0) return 'sleepy'
  if (allDone.value) return 'cheer'
  return 'happy'
})

const greeting = computed(() => {
  if (total.value === 0) return '今天还没有作业哦'
  if (allDone.value) return '全部做完啦，你真棒！'
  if (finishedCount.value === 0) return '今天的作业来啦，一起加油！'
  return '就快做完啦，继续加油～'
})

const syncLabel = computed(() => {
  const at = syncedAt.value
  if (!at) return '正在同步…'
  const pad = (input: number) => `${input}`.padStart(2, '0')
  return `上次同步 ${pad(at.getHours())}:${pad(at.getMinutes())}`
})

/** 糖果进度条：每项作业一格，颜色跟随该作业当前状态。 */
const segments = computed(() =>
  items.value.map((item) => ({
    id: item.id,
    className: {
      completed: 'border-[#229A42] bg-mint-500',
      waiting_confirm: 'border-[#1C7ED6] bg-planet-500',
      rework: 'border-[#D6384E] bg-berry-500',
      pending: 'border-[#F0D6AE] bg-[#FFD9A0]',
    }[item.status],
  })),
)

function statusStyle(status: HomeworkStatus): StatusStyle {
  return STATUS_STYLE[status]
}

function mediaOf(item: HomeworkItem): MediaFile[] {
  return [...item.media_files].sort((left, right) => left.display_order - right.display_order)
}

function isDueSoon(item: HomeworkItem): boolean {
  if (item.homework_type !== 'weekly' || item.status === 'completed') return false
  const today = listDate.value
  return Boolean(today) && item.due_date <= today
}

/** 与后端 `voice_service.reading_text_for_item` 完全一致的朗读文本（降级兜底用）。 */
function readingTextFor(item: HomeworkItem): string {
  return `${item.subject}作业：${item.content}`
}

function speakingItem(itemId: number): boolean {
  return isPlaying(`item-${itemId}`)
}

/** 单条点读：再次点击同一条即停止（`utils/speech` 内部互斥）。 */
function speakHomework(item: HomeworkItem): void {
  void toggleTts(`item-${item.id}`, homeworkTtsUrl(item.id), readingTextFor(item))
}

function clearHighlight(): void {
  if (highlightTimer) {
    clearTimeout(highlightTimer)
    highlightTimer = null
  }
  highlightIds.value = []
}

/** 语音问答回来：高亮命中的作业卡片，并平滑滚动到第一张。 */
function onVoiceAnswered(result: VoiceAskResult): void {
  const ids = result.matched_item_ids.filter((id) => items.value.some((item) => item.id === id))
  if (highlightTimer) {
    clearTimeout(highlightTimer)
    highlightTimer = null
  }
  highlightIds.value = ids
  if (ids.length === 0) return

  highlightTimer = setTimeout(() => {
    highlightTimer = null
    highlightIds.value = []
  }, HIGHLIGHT_MS)

  const target = ids[0]
  requestAnimationFrame(() => {
    document.getElementById(`hw-card-${target}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
}

function replaceItem(updated: HomeworkItem): void {
  items.value = items.value.map((item) => (item.id === updated.id ? updated : item))
}

// ---------------------------------------------------------------------------
// 加载 / 激活 / 静默同步
// ---------------------------------------------------------------------------
function goUnpaired(): void {
  phase.value = 'unpaired'
  items.value = []
  stopPolling()
}

async function loadHomeworks(options: { silent?: boolean } = {}): Promise<void> {
  if (!options.silent) refreshing.value = true
  try {
    const data = await fetchKidHomeworks()
    items.value = data.items
    listDate.value = data.date
    stamp = data.latest_updated_at
    syncedAt.value = new Date()
    phase.value = 'ready'
    startPolling()
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      goUnpaired()
      return
    }
    if (!options.silent) toast.error(errorMessage(err))
  } finally {
    refreshing.value = false
  }
}

/** 30 秒静默同步：仅当后端锚点变化时才替换列表，避免闪烁。 */
async function syncSilently(): Promise<void> {
  if (phase.value !== 'ready' || document.hidden) return
  try {
    const data = await fetchKidHomeworks()
    syncedAt.value = new Date()
    if (data.latest_updated_at !== stamp) {
      items.value = data.items
      listDate.value = data.date
      stamp = data.latest_updated_at
    }
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) goUnpaired()
  }
}

function startPolling(): void {
  if (timer) return
  timer = setInterval(() => {
    void syncSilently()
  }, SYNC_INTERVAL_MS)
}

function stopPolling(): void {
  if (!timer) return
  clearInterval(timer)
  timer = null
}

function onVisibilityChange(): void {
  if (!document.hidden) void syncSilently()
}

async function boot(): Promise<void> {
  const token = typeof route.query.token === 'string' ? route.query.token.trim() : ''

  if (token) {
    phase.value = 'activating'
    try {
      await activateKid(token)
      await router.replace({ path: '/kid' })
      await session.load(true)
    } catch (err) {
      phase.value = 'activate-failed'
      activateError.value =
        err instanceof ApiError && err.status === 401
          ? '这个配对链接不对或已经过期啦'
          : errorMessage(err)
      return
    }
  }

  await loadHomeworks()
}

function retryPairing(): void {
  phase.value = 'activating'
  activateError.value = ''
  void loadHomeworks()
}

// ---------------------------------------------------------------------------
// 打卡 / 撤回 / 看大图
// ---------------------------------------------------------------------------
async function markDone(item: HomeworkItem): Promise<void> {
  if (busyId.value !== null) return
  busyId.value = item.id
  try {
    replaceItem(await markHomeworkDone(item.id))
    toast.success('好棒！已经告诉爸爸妈妈啦～')
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      goUnpaired()
      return
    }
    toast.error(errorMessage(err))
  } finally {
    busyId.value = null
  }
}

async function undoDone(item: HomeworkItem): Promise<void> {
  if (busyId.value !== null) return
  busyId.value = item.id
  try {
    replaceItem(await unmarkHomework(item.id))
    toast.info('已撤回，可以接着做啦')
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      goUnpaired()
      return
    }
    toast.error(errorMessage(err))
  } finally {
    busyId.value = null
  }
}

function openLightbox(item: HomeworkItem, index: number): void {
  const images = mediaOf(item)
  if (images.length === 0) return
  lightbox.value = {
    images,
    index,
    caption: `${item.subject} · ${typeLabel(item.homework_type)}`,
    ttsUrl: homeworkTtsUrl(item.id),
    speakText: readingTextFor(item),
  }
}

onMounted(() => {
  void boot()
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onBeforeUnmount(() => {
  stopPolling()
  clearHighlight()
  // 离开页面时收掉仍在播的点读/问答音频
  stopPlayback()
  document.removeEventListener('visibilitychange', onVisibilityChange)
})
</script>

<template>
  <div class="kid-stage relative min-h-screen overflow-hidden pb-10">
    <!-- 天空云朵 / 星星糖果装饰（纯装饰，不参与交互） -->
    <div class="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden="true">
      <span class="kid-cloud absolute -left-10 top-10 h-28 w-40 rounded-full bg-white/70 blur-[2px]" />
      <span class="kid-cloud kid-cloud--slow absolute -right-12 top-24 h-24 w-36 rounded-full bg-[#E6F4FF]/80 blur-[2px]" />
      <span class="kid-cloud kid-cloud--fast absolute left-1/3 top-[62%] h-20 w-28 rounded-full bg-[#FFEBD6]/80 blur-[2px]" />
      <span class="kid-spark absolute left-[16%] top-[22%] h-3 w-3 rounded-full bg-[#FFD84D]" />
      <span class="kid-spark kid-spark--slow absolute right-[22%] top-[16%] h-2.5 w-2.5 rounded-full bg-[#5FB4FF]" />
      <span class="kid-spark absolute right-[12%] bottom-[18%] h-3 w-3 rounded-full bg-[#34C759]" />
      <span class="kid-spark kid-spark--slow absolute left-[8%] bottom-[26%] h-2 w-2 rounded-full bg-[#FF5C72]" />
    </div>

    <div class="relative mx-auto w-full max-w-[1220px] px-3 sm:px-5 lg:px-7">
      <!-- 顶部伴学欢快头部（仅正式看板展示） -->
      <header
        v-if="phase === 'ready'"
        class="mt-3 rounded-[2rem] border-[3px] border-cream-300 bg-white/85 px-3.5 py-3 shadow-lift backdrop-blur-sm sm:px-5 sm:py-4"
      >
        <div class="flex items-center gap-2.5 sm:gap-4">
          <div class="shrink-0">
            <MascotStar :mood="mascotMood" :size="112" class="hidden sm:block" />
            <MascotStar :mood="mascotMood" :size="60" class="sm:hidden" />
          </div>

          <div class="min-w-0 flex-1">
            <p class="flex flex-wrap items-center gap-x-2 text-[12px] font-bold text-ink-muted sm:text-sm">
              <span v-if="dateLabel">{{ dateLabel }}</span>
              <span class="hidden text-ink-faint sm:inline">·</span>
              <span class="hidden sm:inline">{{ syncLabel }}</span>
            </p>
            <h1 class="mt-0.5 text-base font-extrabold leading-snug text-ink sm:text-2xl">
              {{ greeting }}
            </h1>

            <div class="mt-1.5 flex flex-col gap-1.5 sm:mt-2 sm:flex-row sm:items-center sm:gap-2.5">
              <div class="flex w-full min-w-0 items-center gap-1 sm:w-auto sm:flex-1">
                <span
                  v-for="segment in segments"
                  :key="segment.id"
                  class="h-3 min-w-0 flex-1 rounded-full border-2 transition-all duration-300 sm:h-4"
                  :class="segment.className"
                />
                <span
                  v-if="segments.length === 0"
                  class="h-3 min-w-0 flex-1 rounded-full border-2 border-cream-400 bg-cream-200 sm:h-4"
                />
              </div>
              <span class="shrink-0 text-xs font-extrabold tabular-nums text-ink-soft sm:text-sm">
                做完 <span class="text-[#1E9448]">{{ finishedCount }}</span> / {{ total }} 项
              </span>
            </div>
          </div>

          <button
            type="button"
            class="btn btn-sky h-14 w-14 shrink-0 flex-col gap-0 text-xs rounded-[1.25rem] border-b-[5px] py-0 sm:h-20 sm:w-20 sm:gap-0.5 sm:rounded-[1.4rem] sm:border-b-[6px] sm:text-sm"
            :disabled="refreshing"
            aria-label="刷新作业"
            @click="loadHomeworks()"
          >
            <AppIcon name="refresh" :size="22" :stroke-width="2.6" :class="refreshing ? 'animate-spin' : ''" />
            <span class="hidden font-extrabold sm:inline">刷新</span>
          </button>
        </div>

        <p v-if="waitingCount > 0" class="mt-2 flex items-center gap-1.5 text-[11px] font-bold text-[#1568C0] sm:text-xs">
          <span class="relative flex h-2 w-2">
            <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-planet-400 opacity-75" />
            <span class="relative inline-flex h-2 w-2 rounded-full bg-planet-500" />
          </span>
          有 {{ waitingCount }} 项已经交给爸妈检查啦，等一下下就好
        </p>
      </header>

      <!-- 加载 / 配对失败 / 未配对 -->
      <section
        v-if="phase === 'activating'"
        class="mx-auto mt-4 flex min-h-[62vh] max-w-2xl flex-col items-center justify-center rounded-[2rem] border-[3px] border-cream-300 bg-cream-50 px-6 py-14 text-center shadow-lift"
      >
        <MascotStar mood="thinking" :size="168" />
        <p class="mt-5 text-xl font-extrabold text-ink">正在把这台平板和爸爸妈妈连起来…</p>
        <p class="mt-2 text-sm font-bold text-ink-muted">只要一小会儿，马上就能看到今天的作业啦</p>
      </section>

      <section
        v-else-if="phase === 'activate-failed'"
        class="mx-auto mt-4 flex max-w-2xl flex-col items-center rounded-[2rem] border-[3px] border-[#FFC7D1] bg-cream-50 px-6 py-12 text-center shadow-lift"
      >
        <MascotStar mood="thinking" :size="160" />
        <p class="mt-4 text-xl font-extrabold text-[#C92E46]">配对没有成功呢</p>
        <p class="mt-2 max-w-md text-sm font-bold leading-6 text-ink-muted">
          {{ activateError }}。请让爸爸妈妈重新打开家长工作台里的“平板配对码”，再扫一次就好啦。
        </p>
        <button
          type="button"
          class="btn btn-sky mt-5 rounded-3xl border-b-[6px] px-8 py-3.5 text-lg"
          @click="retryPairing"
        >
          <AppIcon name="refresh" :size="20" :stroke-width="2.6" />
          再试一次
        </button>
      </section>

      <section
        v-else-if="phase === 'unpaired'"
        class="mx-auto mt-4 flex max-w-2xl flex-col items-center rounded-[2rem] border-[3px] border-cream-300 bg-cream-50 px-6 py-12 text-center shadow-lift"
      >
        <MascotStar mood="happy" :size="188" />
        <h2 class="mt-4 text-2xl font-extrabold text-ink sm:text-3xl">这台平板还没配对哦</h2>
        <p class="mt-2.5 max-w-md text-base font-bold leading-7 text-ink-muted">
          请让爸爸妈妈扫码或打开专属配对链接激活平板哦~
        </p>
        <div class="mt-5 flex items-center gap-3 rounded-2xl border-2 border-cream-300 bg-cream-100 px-4 py-3">
          <AppIcon name="qrcode" :size="22" :stroke-width="2.2" class="text-brand-600" />
          <p class="text-left text-xs font-bold leading-5 text-ink-soft">
            爸爸妈妈在家长工作台右上角点「平板配对码」，<br class="hidden sm:inline" />用这台平板扫一扫就配对成功啦
          </p>
        </div>
        <button
          type="button"
          class="btn btn-ghost mt-5 rounded-3xl px-7 py-3 text-base"
          :disabled="refreshing"
          @click="retryPairing"
        >
          <AppIcon name="refresh" :size="18" :stroke-width="2.4" :class="refreshing ? 'animate-spin' : ''" />
          已经配对好了，刷新看看
        </button>
      </section>

      <!-- 正式看板 -->
      <template v-else>
        <!-- T3.2：大麦克风语音问答（想了半天不知道怎么写，就问小星仔） -->
        <VoiceRecorderBar @answered="onVoiceAnswered" />

        <section
          v-if="total === 0"
          class="mx-auto mt-4 flex max-w-2xl flex-col items-center rounded-[2rem] border-[3px] border-cream-300 bg-cream-50 px-6 py-14 text-center shadow-lift"
        >
          <MascotStar mood="sleepy" :size="180" />
          <h2 class="mt-4 text-xl font-extrabold text-ink sm:text-2xl">今天还没有作业哦</h2>
          <p class="mt-2 max-w-lg text-base font-bold leading-7 text-ink-muted">
            爸爸妈妈还没上传今天的作业哦，可以先休息一会儿，等下点刷新看看~
          </p>
          <button
            type="button"
            class="btn btn-sky mt-5 rounded-3xl border-b-[6px] px-7 py-3.5 text-lg"
            :disabled="refreshing"
            @click="loadHomeworks()"
          >
            <AppIcon name="refresh" :size="20" :stroke-width="2.6" :class="refreshing ? 'animate-spin' : ''" />
            刷新看看
          </button>
        </section>

        <main v-else class="mt-4 grid items-start gap-4 lg:grid-cols-2">
          <article
            v-for="item in items"
            :id="`hw-card-${item.id}`"
            :key="item.id"
            class="relative flex flex-col overflow-hidden rounded-[1.75rem] border-[3px] bg-white shadow-lift transition-shadow duration-300"
            :class="[statusStyle(item.status).border, highlightIds.includes(item.id) ? 'hw-hit' : '']"
          >
            <!-- 状态色顶角糖果 -->
            <span
              class="pointer-events-none absolute -right-8 -top-8 h-24 w-24 rounded-full opacity-40"
              :class="statusStyle(item.status).banner"
            />

            <div class="relative flex flex-wrap items-center gap-2 px-4 pt-3.5">
              <SubjectBadge :subject="item.subject" size="md" />
              <span class="chip bg-cream-200 text-ink-soft ring-cream-400">{{ typeLabel(item.homework_type) }}</span>
              <span
                v-if="isDueSoon(item)"
                class="chip bg-[#FFEFF3] text-[#C92E46] ring-[#FFC7D1]"
              >
                今天要交
              </span>
              <span v-else class="chip bg-cream-100 text-ink-faint ring-cream-300">
                截止 {{ monthDayLabel(item.due_date) }}
              </span>

              <!-- T3.2 单条点读小喇叭：播放中切换为“⏹ 停止” -->
              <button
                type="button"
                class="btn btn-sky ml-auto shrink-0 rounded-full border-b-[5px] px-3 py-1.5 text-xs sm:text-sm"
                :class="speakingItem(item.id) ? 'speaking' : ''"
                :aria-label="speakingItem(item.id) ? `停止朗读${item.subject}作业` : `读给我听${item.subject}作业`"
                @click="speakHomework(item)"
              >
                <span class="text-sm" aria-hidden="true">{{ speakingItem(item.id) ? '⏹' : '🔊' }}</span>
                {{ speakingItem(item.id) ? '停止' : '读给我听' }}
              </button>
            </div>

            <p class="relative whitespace-pre-wrap px-4 pt-3 text-lg font-bold leading-8 text-ink sm:text-xl">
              {{ item.content }}
            </p>

            <div v-if="mediaOf(item).length > 0" class="relative flex flex-wrap gap-2.5 px-4 pt-3.5">
              <button
                v-for="(image, index) in mediaOf(item)"
                :key="image.id"
                type="button"
                class="group relative h-24 w-24 overflow-hidden rounded-2xl border-[3px] border-cream-300 transition active:scale-95 sm:h-28 sm:w-28"
                :aria-label="`放大看 ${image.original_name}`"
                @click="openLightbox(item, index)"
              >
                <img :src="image.url" :alt="image.original_name" class="h-full w-full object-cover" loading="lazy" />
                <span
                  class="absolute bottom-1 right-1 flex h-7 w-7 items-center justify-center rounded-full bg-planet-500 text-white shadow-md"
                >
                  <AppIcon name="zoom-in" :size="15" :stroke-width="2.6" />
                </span>
              </button>
            </div>

            <!-- 鲜明状态标识 -->
            <div class="relative mt-3.5 px-4">
              <div
                class="flex items-center gap-2 rounded-2xl px-3.5 py-2.5 text-sm font-extrabold sm:text-base"
                :class="statusStyle(item.status).banner"
              >
                <span class="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-white/70">
                  <AppIcon :name="statusStyle(item.status).icon" :size="17" :stroke-width="2.8" />
                </span>
                {{ statusStyle(item.status).label }}
              </div>
            </div>

            <!-- 卡片主操作区 -->
            <div class="relative mt-auto px-4 pb-4 pt-3">
              <button
                v-if="item.status === 'pending' || item.status === 'rework'"
                type="button"
                class="btn btn-success w-full rounded-3xl border-b-[8px] py-4 text-xl font-extrabold active:border-b-[4px] sm:py-5 sm:text-2xl"
                :disabled="busyId !== null"
                @click="markDone(item)"
              >
                <span
                  v-if="busyId === item.id"
                  class="h-5 w-5 animate-spin rounded-full border-[3px] border-white/40 border-t-white"
                />
                <span v-else class="text-2xl">✅</span>
                我做完啦！
              </button>

              <div v-else-if="item.status === 'waiting_confirm'" class="flex flex-col items-stretch gap-2">
                <p class="text-center text-sm font-bold text-ink-muted">
                  已经交给爸爸妈妈啦，等他们检查一下就通过啦
                </p>
                <button
                  type="button"
                  class="btn btn-ghost w-full rounded-2xl py-2.5 text-sm"
                  :disabled="busyId !== null"
                  @click="undoDone(item)"
                >
                  <span
                    v-if="busyId === item.id"
                    class="h-4 w-4 animate-spin rounded-full border-2 border-ink-faint/40 border-t-ink-faint"
                  />
                  <AppIcon v-else name="arrow-left" :size="16" :stroke-width="2.4" />
                  点错了，撤回
                </button>
              </div>

              <div
                v-else
                class="flex items-center justify-center gap-2 rounded-2xl border-2 border-[#B4EBC6] bg-[#E3F9EA] py-3 text-base font-extrabold text-[#14793B]"
              >
                <span class="text-xl">🏆</span>
                这项已经通过啦，超厉害！
              </div>
            </div>
          </article>
        </main>

        <p class="mt-5 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 text-center text-[11px] font-bold text-ink-faint sm:text-xs">
          <span>作业每 30 秒自动更新一次</span>
          <span class="hidden sm:inline">·</span>
          <span>有新的作业就会出现啦</span>
        </p>
      </template>
    </div>

    <ImageLightbox
      v-if="lightbox"
      :images="lightbox.images"
      :initial-index="lightbox.index"
      :caption="lightbox.caption"
      :tts-url="lightbox.ttsUrl"
      :speak-text="lightbox.speakText"
      @close="lightbox = null"
    />
  </div>
</template>

<style scoped>
/* 孩子端专属：更饱和的天空糖果底 + 缓慢漂浮的云朵 */
.kid-stage {
  background-color: #fff9ee;
  background-image: radial-gradient(120% 80% at 10% -18%, #d8eeff 0%, rgba(216, 238, 255, 0) 62%),
    radial-gradient(110% 70% at 96% -10%, #ffe1bf 0%, rgba(255, 225, 191, 0) 60%),
    radial-gradient(90% 60% at 50% 112%, #ffeccf 0%, rgba(255, 236, 207, 0) 72%);
}

.kid-cloud {
  animation: kid-drift 16s ease-in-out infinite;
}

.kid-cloud--slow {
  animation-duration: 22s;
  animation-delay: -6s;
}

.kid-cloud--fast {
  animation-duration: 12s;
  animation-delay: -3s;
}

.kid-spark {
  animation: kid-twinkle 3.4s ease-in-out infinite;
}

.kid-spark--slow {
  animation-duration: 4.8s;
  animation-delay: -1.6s;
}

@keyframes kid-drift {
  0%,
  100% {
    transform: translate3d(0, 0, 0);
  }
  50% {
    transform: translate3d(18px, -10px, 0);
  }
}

@keyframes kid-twinkle {
  0%,
  100% {
    opacity: 0.45;
    transform: scale(0.85);
  }
  50% {
    opacity: 1;
    transform: scale(1.15);
  }
}

/* T3.2：语音问答命中的卡片橙框高亮（用 box-shadow 描边，不改变布局、卡片不跳动） */
.hw-hit {
  box-shadow: 0 0 0 5px rgba(255, 138, 43, 0.55), 0 0 26px 6px rgba(255, 138, 43, 0.3),
    0 4px 0 rgba(245, 180, 100, 0.18);
  animation: kid-hit 1.5s ease-in-out infinite;
}

/* 卡片小喇叭正在朗读时的轻微呼吸 */
.speaking {
  animation: kid-speak 1.1s ease-in-out infinite;
}

@keyframes kid-hit {
  0%,
  100% {
    box-shadow: 0 0 0 4px rgba(255, 138, 43, 0.45), 0 0 20px 4px rgba(255, 138, 43, 0.24),
      0 4px 0 rgba(245, 180, 100, 0.18);
  }
  50% {
    box-shadow: 0 0 0 7px rgba(255, 138, 43, 0.62), 0 0 30px 8px rgba(255, 138, 43, 0.36),
      0 4px 0 rgba(245, 180, 100, 0.18);
  }
}

@keyframes kid-speak {
  0%,
  100% {
    transform: scale(1);
  }
  50% {
    transform: scale(1.05);
  }
}

@media (prefers-reduced-motion: reduce) {
  .kid-cloud,
  .kid-spark,
  .hw-hit,
  .speaking {
    animation: none;
  }
}
</style>
