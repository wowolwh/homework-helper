<script setup lang="ts">
/**
 * PG-03 家长作业工作台。
 *
 * 左侧：快速投喂（Ctrl+V 混贴文字与截图 / 多图上传 / AI 解析失败兜底）。
 * 右侧：日期切换后的作业清单、状态概览、编辑/删除/原图查看。
 * 入口守卫与 401 处理统一回到 /parent/login。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { ApiError, errorMessage } from '../api/http'
import {
  confirmHomework,
  createSubmission,
  deleteHomework,
  fetchHomeworks,
  fetchPendingHistory,
  retrySubmission,
  reworkHomework,
} from '../api/parent'
import type {
  HomeworkItem,
  HomeworkStatus,
  LightboxImage,
  MediaFile,
  SubmissionResult,
} from '../api/types'
import AppIcon from '../components/AppIcon.vue'
import BaseModal from '../components/BaseModal.vue'
import HomeworkEditorModal from '../components/HomeworkEditorModal.vue'
import ImageLightbox from '../components/ImageLightbox.vue'
import MascotStar from '../components/MascotStar.vue'
import PairingCodeModal from '../components/PairingCodeModal.vue'
import SubjectBadge from '../components/SubjectBadge.vue'
import { toast } from '../composables/useToast'
import { session } from '../stores/session'
import { monthDayLabel, formatTimestamp, shiftDate, todayString, weekdayLabel } from '../utils/date'
import { STATUS_ORDER, statusMeta, typeLabel } from '../utils/format'
import { createPreviewUrl, imageFilesFromDataTransfer, pickImageFiles, releasePreviewUrl } from '../utils/image'

const MAX_FEED_IMAGES = 9

interface PendingImage {
  key: string
  file: File
  url: string
}

interface EditorState {
  key: number
  mode: 'create' | 'edit'
  item: HomeworkItem | null
  date: string
  fromFailure: boolean
  prefill: { content?: string; media?: MediaFile[] } | null
}

const router = useRouter()

const selectedDate = ref(todayString())
const items = ref<HomeworkItem[]>([])
const listLoading = ref(false)
const listError = ref('')

const text = ref('')
const pendingImages = ref<PendingImage[]>([])
const submitting = ref(false)
const retrying = ref(false)
const feedError = ref('')
const dragActive = ref(false)
const failure = ref<SubmissionResult | null>(null)

const editor = ref<EditorState | null>(null)
const lightbox = ref<{ images: LightboxImage[]; index: number; caption: string } | null>(null)
const pairingOpen = ref(false)
const deleteTarget = ref<HomeworkItem | null>(null)
const deleting = ref(false)

/** 二次确认（T2.2）：待确认置顶区、近期未结历史提醒与单条操作中的乐观锁。 */
const historyItems = ref<HomeworkItem[]>([])
const historyOpen = ref(false)
const historyLoading = ref(false)
const actionId = ref<number | null>(null)

/** 删除确认弹层内展示的快照，避免模板中对可空对象反复判空。 */
const deleteSubject = computed(() => deleteTarget.value?.subject ?? '')
const deleteTypeLabel = computed(() =>
  deleteTarget.value ? typeLabel(deleteTarget.value.homework_type) : '',
)
const deleteContent = computed(() => deleteTarget.value?.content ?? '')

const textareaRef = ref<HTMLTextAreaElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

const isToday = computed(() => selectedDate.value === todayString())
const dateLabel = computed(() => `${monthDayLabel(selectedDate.value)} ${weekdayLabel(selectedDate.value)}`)

const statusCounts = computed<Record<HomeworkStatus, number>>(() => {
  const counts: Record<HomeworkStatus, number> = {
    pending: 0,
    waiting_confirm: 0,
    completed: 0,
    rework: 0,
  }
  for (const item of items.value) counts[item.status] += 1
  return counts
})

/** 待家长确认的条目置顶展示（最近提交的排前面）。 */
const waitingItems = computed(() =>
  items.value
    .filter((item) => item.status === 'waiting_confirm')
    .sort((left, right) => {
      const leftAt = left.kid_marked_at ?? left.updated_at
      const rightAt = right.kid_marked_at ?? right.updated_at
      if (leftAt === rightAt) return left.id - right.id
      return leftAt < rightAt ? 1 : -1
    }),
)

// ---------------------------------------------------------------------------
// 作业清单
// ---------------------------------------------------------------------------
async function loadHomeworks(): Promise<void> {
  listLoading.value = true
  listError.value = ''
  try {
    const data = await fetchHomeworks(selectedDate.value)
    items.value = data.items
  } catch (err) {
    handleFatalError(err)
    listError.value = errorMessage(err)
    items.value = []
  } finally {
    listLoading.value = false
  }
}

function handleFatalError(err: unknown): void {
  if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
    session.reset()
    toast.error('登录已失效，请重新登录')
    void router.replace({ name: 'parent-login' })
  }
}

watch(selectedDate, () => {
  void loadHomeworks()
})

onMounted(() => {
  void loadHomeworks()
  void loadPendingHistory()
})

// ---------------------------------------------------------------------------
// 二次确认与近期未结历史（FN-003 / T2.2）
// ---------------------------------------------------------------------------
async function loadPendingHistory(): Promise<void> {
  historyLoading.value = true
  try {
    const data = await fetchPendingHistory(7)
    historyItems.value = data.items
  } catch (err) {
    handleFatalError(err)
    historyItems.value = []
  } finally {
    historyLoading.value = false
  }
}

/** 就地同步列表与历史提醒，让四态统计数字立刻跟着变。 */
function syncItem(updated: HomeworkItem): void {
  if (items.value.some((item) => item.id === updated.id)) {
    items.value = items.value.map((item) => (item.id === updated.id ? updated : item))
  }
  historyItems.value = historyItems.value.map((item) => (item.id === updated.id ? updated : item))
}

async function confirmItem(item: HomeworkItem): Promise<void> {
  if (actionId.value !== null) return
  actionId.value = item.id
  try {
    syncItem(await confirmHomework(item.id))
    toast.success('已确认完成，孩子平板会自动同步')
    await loadPendingHistory()
  } catch (err) {
    handleFatalError(err)
    toast.error(errorMessage(err))
  } finally {
    actionId.value = null
  }
}

async function reworkItem(item: HomeworkItem): Promise<void> {
  if (actionId.value !== null) return
  actionId.value = item.id
  try {
    syncItem(await reworkHomework(item.id))
    toast.success('已退回重做，孩子平板会看到订正提醒')
    await loadPendingHistory()
    if (item.assigned_date !== selectedDate.value) void loadHomeworks()
  } catch (err) {
    handleFatalError(err)
    toast.error(errorMessage(err))
  } finally {
    actionId.value = null
  }
}

function stepDate(days: number): void {
  selectedDate.value = shiftDate(selectedDate.value, days)
}

function mediaOf(item: HomeworkItem): MediaFile[] {
  return [...item.media_files].sort((left, right) => left.display_order - right.display_order)
}

function isOverdue(item: HomeworkItem): boolean {
  return item.status !== 'completed' && item.due_date < todayString()
}

function openItemLightbox(item: HomeworkItem, index: number): void {
  lightbox.value = {
    images: mediaOf(item),
    index,
    caption: `${item.subject} · ${typeLabel(item.homework_type)}`,
  }
}

// ---------------------------------------------------------------------------
// 投喂
// ---------------------------------------------------------------------------
function clearPending(): void {
  pendingImages.value.forEach((image) => releasePreviewUrl(image.url))
  pendingImages.value = []
}

function addPendingImages(files: File[]): void {
  if (files.length === 0) return
  const picked = pickImageFiles(files)
  if (picked.rejected.length > 0) toast.error(picked.rejected[0]!)
  if (picked.accepted.length === 0) return

  const room = MAX_FEED_IMAGES - pendingImages.value.length
  if (room <= 0) {
    toast.info(`一次最多处理 ${MAX_FEED_IMAGES} 张截图`)
    return
  }

  const accepted = picked.accepted.slice(0, room)
  const stamp = Date.now()
  pendingImages.value = [
    ...pendingImages.value,
    ...accepted.map((file, index) => ({
      key: `${stamp}-${index}-${file.size}`,
      file,
      url: createPreviewUrl(file),
    })),
  ]

  if (picked.accepted.length > room) {
    toast.info(`一次最多 ${MAX_FEED_IMAGES} 张，已保留前 ${room} 张`)
  }
}

function removePending(key: string): void {
  const target = pendingImages.value.find((image) => image.key === key)
  if (target) releasePreviewUrl(target.url)
  pendingImages.value = pendingImages.value.filter((image) => image.key !== key)
}

async function onPaste(event: ClipboardEvent): Promise<void> {
  const data = event.clipboardData
  if (!data) return

  const files = imageFilesFromDataTransfer(data)
  const plainText = data.getData('text/plain')
  if (files.length === 0 && !plainText) return

  event.preventDefault()
  const target = event.target as HTMLTextAreaElement | null

  if (plainText) {
    const start = target?.selectionStart ?? text.value.length
    const end = target?.selectionEnd ?? start
    text.value = text.value.slice(0, start) + plainText + text.value.slice(end)
    await nextTick()
    if (target) {
      const caret = start + plainText.length
      target.setSelectionRange(caret, caret)
    }
  }

  if (files.length > 0) addPendingImages(files)
}

function onDrop(event: DragEvent): void {
  dragActive.value = false
  const files = event.dataTransfer?.files
  if (files && files.length > 0) addPendingImages(Array.from(files))
}

function openFilePicker(): void {
  fileInputRef.value?.click()
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = input.files ? Array.from(input.files) : []
  input.value = ''
  addPendingImages(files)
}

function applySubmissionResult(result: SubmissionResult, source: 'submit' | 'retry'): void {
  const status = result.submission.parse_status

  if (status === 'parsed') {
    const count = result.homework_items.length
    failure.value = null
    feedError.value = ''
    text.value = ''
    clearPending()
    toast.success(count > 0 ? `已整理出 ${count} 条作业` : '解析完成')
    void loadHomeworks()
    return
  }

  failure.value = result
  if (source === 'submit') clearPending()
  if (!result.submission.raw_text) text.value = ''
  toast.error(
    status === 'empty' ? '没有识别出明确的作业条目' : 'AI 解析未成功，可重试或转为手动新建',
  )
}

async function submitFeed(): Promise<void> {
  if (submitting.value || retrying.value) return
  const value = text.value.trim()
  if (!value && pendingImages.value.length === 0) {
    feedError.value = '请先粘贴作业文字，或添加至少一张截图'
    textareaRef.value?.focus()
    return
  }

  submitting.value = true
  feedError.value = ''
  try {
    const result = await createSubmission(
      value,
      pendingImages.value.map((image) => image.file),
    )
    applySubmissionResult(result, 'submit')
  } catch (err) {
    handleFatalError(err)
    feedError.value = errorMessage(err)
  } finally {
    submitting.value = false
  }
}

async function retryParse(): Promise<void> {
  const target = failure.value
  if (!target || retrying.value) return

  retrying.value = true
  feedError.value = ''
  try {
    const result = await retrySubmission(target.submission.id, text.value.trim())
    applySubmissionResult(result, 'retry')
  } catch (err) {
    handleFatalError(err)
    feedError.value = errorMessage(err)
  } finally {
    retrying.value = false
  }
}

function openFailureLightbox(index: number): void {
  const images = failure.value?.media_files ?? []
  if (images.length === 0) return
  lightbox.value = { images, index, caption: '投喂原图' }
}

// ---------------------------------------------------------------------------
// 弹层与操作
// ---------------------------------------------------------------------------
function openCreate(): void {
  editor.value = {
    key: Date.now(),
    mode: 'create',
    item: null,
    date: selectedDate.value,
    fromFailure: false,
    prefill: null,
  }
}

function openEdit(item: HomeworkItem): void {
  editor.value = {
    key: Date.now(),
    mode: 'edit',
    item,
    date: selectedDate.value,
    fromFailure: false,
    prefill: null,
  }
}

function convertToManual(): void {
  const source = failure.value
  editor.value = {
    key: Date.now(),
    mode: 'create',
    item: null,
    date: todayString(),
    fromFailure: Boolean(source),
    prefill: {
      content: text.value.trim() || source?.submission.raw_text || '',
      media: source?.media_files ?? [],
    },
  }
}

function onEditorSaved(saved: HomeworkItem): void {
  const wasFromFailure = editor.value?.fromFailure ?? false
  editor.value = null

  if (wasFromFailure) {
    failure.value = null
    text.value = ''
    clearPending()
  }

  if (saved.assigned_date !== selectedDate.value) {
    selectedDate.value = saved.assigned_date
  } else {
    void loadHomeworks()
  }
}

function askDelete(item: HomeworkItem): void {
  deleteTarget.value = item
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleting.value) return

  deleting.value = true
  try {
    await deleteHomework(target.id)
    deleteTarget.value = null
    toast.success('已删除该条作业')
    await loadHomeworks()
  } catch (err) {
    handleFatalError(err)
    toast.error(errorMessage(err))
  } finally {
    deleting.value = false
  }
}

async function logout(): Promise<void> {
  try {
    await session.logout()
  } catch (err) {
    toast.error(errorMessage(err))
  }
  await router.replace({ name: 'parent-login' })
}

onBeforeUnmount(() => {
  clearPending()
})
</script>

<template>
  <div class="min-h-screen pb-16">
    <header class="sticky top-0 z-30 border-b-2 border-cream-300/80 bg-cream-50/90 backdrop-blur">
      <div class="mx-auto flex max-w-7xl flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2.5 sm:px-6">
        <div class="order-1 flex items-center gap-2.5">
          <span class="flex h-11 w-11 items-center justify-center rounded-2xl border-2 border-cream-400 bg-white">
            <MascotStar mood="happy" :size="38" still />
          </span>
          <div class="leading-tight">
            <p class="text-sm font-extrabold text-ink">
              作业小帮手<span class="hidden sm:inline"> · 家长工作台</span>
            </p>
            <p class="hidden text-[11px] font-medium text-ink-muted sm:block">整理作业 · 核对清单 · 生成平板配对码</p>
          </div>
        </div>

        <div class="order-2 ml-auto flex items-center gap-1.5 sm:order-3 sm:ml-auto lg:ml-0">
          <button type="button" class="btn btn-primary px-3 py-2" @click="openCreate">
            <AppIcon name="plus" :size="16" :stroke-width="2.4" />
            <span class="hidden sm:inline">手动新增作业</span>
            <span class="sm:hidden">新增</span>
          </button>
          <button
            type="button"
            class="btn btn-ghost px-3 py-2"
            aria-label="平板配对码"
            title="平板配对码"
            @click="pairingOpen = true"
          >
            <AppIcon name="qrcode" :size="16" :stroke-width="2.2" />
            <span class="hidden sm:inline">平板配对码</span>
          </button>
          <button
            type="button"
            class="btn btn-ghost px-2.5 py-2 text-ink-muted"
            aria-label="退出登录"
            title="退出登录"
            @click="logout"
          >
            <AppIcon name="logout" :size="16" :stroke-width="2.2" />
          </button>
        </div>

        <div class="order-3 w-full sm:order-2 sm:ml-auto sm:w-auto">
          <div class="flex w-full items-center gap-1 rounded-full border-2 border-cream-400 bg-white/80 p-1 sm:w-auto">
            <button
              type="button"
              class="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted transition hover:bg-cream-200 hover:text-ink"
              aria-label="前一天"
              @click="stepDate(-1)"
            >
              <AppIcon name="chevron-left" :size="16" :stroke-width="2.4" />
            </button>
            <label
              class="relative flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-full bg-cream-100 px-2.5 py-1.5 text-sm font-bold text-ink-soft transition hover:bg-cream-200 sm:flex-none sm:justify-start"
            >
              <AppIcon name="calendar" :size="15" class="text-brand-500" />
              <span>{{ dateLabel }}</span>
              <span v-if="isToday" class="chip bg-brand-100 px-1.5 py-0 text-[10px] text-[#B04F10] ring-brand-200">今天</span>
              <input
                v-model="selectedDate"
                type="date"
                class="absolute inset-0 h-full w-full cursor-pointer opacity-0"
                aria-label="选择作业日期"
              />
            </label>
            <button
              type="button"
              class="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted transition hover:bg-cream-200 hover:text-ink"
              aria-label="后一天"
              @click="stepDate(1)"
            >
              <AppIcon name="chevron-right" :size="16" :stroke-width="2.4" />
            </button>
          </div>
        </div>
      </div>
    </header>

    <main class="mx-auto max-w-7xl px-4 py-5 sm:px-6 lg:py-7">
      <div class="grid gap-5 lg:grid-cols-[minmax(0,430px)_minmax(0,1fr)] lg:items-start">
        <!-- 快速投喂 -->
        <section class="card lg:sticky lg:top-[92px]">
          <header class="border-b-2 border-cream-300 bg-cream-100 px-5 py-4">
            <h2 class="flex items-center gap-2 text-base font-extrabold text-ink">
              <span class="flex h-7 w-7 items-center justify-center rounded-xl bg-brand-100 text-brand-600">
                <AppIcon name="sparkles" :size="16" :stroke-width="2.2" />
              </span>
              快速投喂
            </h2>
            <p class="mt-1.5 text-xs font-medium leading-5 text-ink-muted">
              直接 <kbd class="kbd">Ctrl</kbd> + <kbd class="kbd">V</kbd>
              粘贴微信里的文字和截图，AI 会自动拆成作业条目
            </p>
          </header>

          <div class="px-5 py-4">
            <label class="sr-only" for="feed-text">作业原文</label>
            <textarea
              id="feed-text"
              ref="textareaRef"
              v-model="text"
              class="field min-h-[132px] resize-y leading-6"
              placeholder="在这里粘贴老师发的作业文字…&#10;（也可以直接 Ctrl+V 粘贴截图）"
              @paste="onPaste"
            />

            <div
              class="mt-3 rounded-2xl border-2 border-dashed p-2.5 transition"
              :class="dragActive ? 'border-brand-400 bg-brand-50' : 'border-cream-400 bg-cream-100/80'"
              @dragover.prevent="dragActive = true"
              @dragleave.prevent="dragActive = false"
              @drop.prevent="onDrop"
            >
              <div v-if="pendingImages.length > 0" class="flex flex-wrap gap-2">
                <div v-for="image in pendingImages" :key="image.key" class="group relative h-20 w-20">
                  <img
                    :src="image.url"
                    :alt="image.file.name"
                    class="h-full w-full rounded-xl border-2 border-cream-400 object-cover"
                  />
                  <button
                    type="button"
                    class="absolute -right-1.5 -top-1.5 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white bg-berry-500 text-white shadow-md transition hover:bg-berry-700"
                    aria-label="移除这张图片"
                    @click="removePending(image.key)"
                  >
                    <AppIcon name="close" :size="12" :stroke-width="2.6" />
                  </button>
                </div>
              </div>

              <div class="flex flex-wrap items-center justify-between gap-2" :class="pendingImages.length ? 'mt-2' : ''">
                <p class="text-xs font-medium text-ink-muted">
                  {{ dragActive ? '松开即可添加截图' : `待上传 ${pendingImages.length} 张 · 支持拖拽或多选` }}
                </p>
                <button type="button" class="link-btn" @click="openFilePicker">
                  <AppIcon name="image" :size="14" />
                  选择图片
                </button>
              </div>
              <input
                ref="fileInputRef"
                type="file"
                class="hidden"
                accept="image/*"
                multiple
                @change="onFileChange"
              />
            </div>

            <button
              type="button"
              class="btn btn-primary mt-4 w-full py-3 text-base"
              :disabled="submitting || retrying"
              @click="submitFeed"
            >
              <span v-if="submitting" class="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
              <AppIcon v-else name="sparkles" :size="18" :stroke-width="2.2" />
              {{ submitting ? 'AI 解析中，请稍候…' : '智能整理提交' }}
            </button>

            <p v-if="feedError" class="mt-2 rounded-xl bg-berry-50 px-3 py-2 text-xs font-medium leading-5 text-[#B22C40]">{{ feedError }}</p>

            <div
              v-if="submitting"
              class="mt-3 flex items-center gap-2 rounded-2xl border-2 border-cream-300 bg-cream-100 px-3 py-2"
            >
              <MascotStar mood="thinking" :size="44" still class="shrink-0" />
              <p class="text-xs font-medium leading-5 text-ink-muted">小星仔正在读这份作业，马上就好…</p>
            </div>

            <div v-if="failure" class="mt-4 rounded-2xl border-2 border-[#F6D49B] bg-[#FFF6E4] p-3.5">
              <div class="flex gap-2">
                <MascotStar mood="thinking" :size="52" still class="shrink-0" />
                <div class="min-w-0 flex-1">
                  <p class="text-sm font-extrabold text-[#8E3A0E]">
                    {{ failure.submission.parse_status === 'empty' ? '没识别出明确的作业条目' : '这次 AI 解析没成功' }}
                  </p>
                  <p class="mt-1 text-xs font-medium leading-5 text-[#A4611F]">
                    {{ failure.submission.error_message || '原文与截图都已保留，可以修改文字后重试，或直接转为手动新建。' }}
                  </p>

                  <div v-if="failure.media_files.length > 0" class="mt-2.5 flex flex-wrap gap-1.5">
                    <button
                      v-for="(image, index) in failure.media_files"
                      :key="image.id"
                      type="button"
                      class="h-12 w-12 overflow-hidden rounded-xl border-2 border-[#F6D49B] transition hover:border-brand-400"
                      :aria-label="`查看 ${image.original_name}`"
                      @click="openFailureLightbox(index)"
                    >
                      <img :src="image.url" :alt="image.original_name" class="h-full w-full object-cover" loading="lazy" />
                    </button>
                  </div>

                  <div class="mt-3 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      class="btn btn-sky px-3 py-2 text-xs"
                      :disabled="retrying"
                      @click="retryParse"
                    >
                      <span v-if="retrying" class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                      <AppIcon v-else name="refresh" :size="14" :stroke-width="2.4" />
                      {{ retrying ? '重试中…' : '重试解析' }}
                    </button>
                    <button
                      type="button"
                      class="btn btn-primary px-3 py-2 text-xs"
                      @click="convertToManual"
                    >
                      <AppIcon name="edit" :size="14" :stroke-width="2.4" />
                      转为手动新建
                    </button>
                    <button type="button" class="link-btn text-[#A4611F]" @click="failure = null">忽略</button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- 作业清单 -->
        <section class="space-y-4">
          <div class="flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 class="text-lg font-extrabold text-ink">{{ dateLabel }} 的作业</h2>
              <p class="mt-0.5 text-xs font-medium text-ink-muted">
                共 {{ items.length }} 条 · 同时展示未完成的周作业
              </p>
            </div>
            <div class="flex items-center gap-1.5">
              <button v-if="!isToday" type="button" class="link-btn" @click="selectedDate = todayString()">
                回到今天
              </button>
              <button
                type="button"
                class="btn btn-ghost px-2.5 py-2 text-ink-muted"
                :disabled="listLoading"
                aria-label="刷新列表"
                @click="loadHomeworks"
              >
                <AppIcon name="refresh" :size="16" :stroke-width="2.2" :class="listLoading ? 'animate-spin' : ''" />
              </button>
            </div>
          </div>

          <div class="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div
              v-for="status in STATUS_ORDER"
              :key="status"
              class="rounded-2xl border-2 border-cream-400 px-3.5 py-2.5 shadow-card"
              :class="statusMeta(status).surface"
            >
              <p class="text-xs font-bold text-ink-muted">{{ statusMeta(status).label }}</p>
              <p class="mt-0.5 text-2xl font-extrabold tabular-nums" :class="statusMeta(status).accent">
                {{ statusCounts[status] }}
              </p>
            </div>
          </div>

          <!-- 待家长确认置顶区：女儿已在平板上点了“我做完啦” -->
          <section
            v-if="waitingItems.length > 0"
            class="overflow-hidden rounded-3xl border-2 border-[#B6DFFF] bg-[#F4FAFF] shadow-card"
          >
            <header class="flex items-center gap-2.5 border-b-2 border-[#CDE9FF] bg-[#E3F2FF] px-4 py-3">
              <span class="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-[#1B74D4]">
                <AppIcon name="clock" :size="19" :stroke-width="2.4" />
              </span>
              <div class="min-w-0">
                <p class="flex flex-wrap items-center gap-1.5 text-sm font-extrabold text-[#1568C0]">
                  女儿已提交，待你确认
                  <span class="chip bg-white px-1.5 py-0 text-[10px] text-[#1B74D4] ring-[#B6DFFF]">
                    {{ waitingItems.length }} 项
                  </span>
                </p>
                <p class="mt-0.5 text-[11px] font-medium leading-4 text-[#3D82C9]">
                  检查没问题就点“确认完成”，需要订正就“退回重做”，孩子平板会自动同步
                </p>
              </div>
            </header>
            <ul class="divide-y-2 divide-[#E1F0FF]">
              <li v-for="item in waitingItems" :key="item.id" class="px-4 py-3">
                <div class="flex flex-wrap items-center gap-2">
                  <SubjectBadge :subject="item.subject" />
                  <span class="text-[11px] font-medium text-ink-faint">
                    {{ typeLabel(item.homework_type) }} · 提交于 {{ formatTimestamp(item.kid_marked_at) }}
                  </span>
                </div>
                <p class="mt-1.5 whitespace-pre-wrap text-sm leading-6 text-ink">{{ item.content }}</p>
                <div class="mt-2.5 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    class="btn btn-success px-4 py-2 text-xs"
                    :disabled="actionId !== null"
                    @click="confirmItem(item)"
                  >
                    <span
                      v-if="actionId === item.id"
                      class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white"
                    />
                    <span v-else>✅</span>
                    确认完成
                  </button>
                  <button
                    type="button"
                    class="btn btn-danger px-4 py-2 text-xs"
                    :disabled="actionId !== null"
                    @click="reworkItem(item)"
                  >
                    <span v-if="actionId !== item.id">🔄</span>
                    退回重做
                  </button>
                </div>
              </li>
            </ul>
          </section>

          <!-- 近期未结历史作业：可折叠轻提醒 -->
          <section
            v-if="historyItems.length > 0 || historyLoading"
            class="overflow-hidden rounded-2xl border-2 border-[#F6D49B] bg-[#FFF6E4]"
          >
            <button
              type="button"
              class="flex w-full items-center gap-2 px-4 py-3 text-left transition hover:bg-[#FFEFD6]"
              :aria-expanded="historyOpen"
              @click="historyOpen = !historyOpen"
            >
              <span class="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-white text-[#C76B00]">
                <AppIcon name="alert" :size="17" :stroke-width="2.4" />
              </span>
              <span class="min-w-0 flex-1 text-sm font-extrabold leading-5 text-[#8E3A0E]">
                过去 7 天还有
                <span class="tabular-nums text-[#C92E46]">{{ historyItems.length }}</span>
                项未确认作业
                <span class="hidden font-medium text-[#A4611F] sm:inline">，点击展开补确认</span>
              </span>
              <AppIcon
                name="chevron-right"
                :size="16"
                :stroke-width="2.6"
                class="shrink-0 text-[#A4611F] transition-transform"
                :class="historyOpen ? 'rotate-90' : ''"
              />
            </button>

            <div v-if="historyOpen" class="border-t-2 border-[#F6D49B] bg-white/70 px-4 py-3">
              <p v-if="historyLoading && historyItems.length === 0" class="text-xs font-medium text-ink-muted">
                正在查看历史作业…
              </p>
              <ul v-else class="space-y-2.5">
                <li
                  v-for="item in historyItems"
                  :key="item.id"
                  class="rounded-2xl border-2 border-[#F6D49B]/70 bg-white px-3.5 py-3"
                >
                  <div class="flex flex-wrap items-center gap-2">
                    <SubjectBadge :subject="item.subject" />
                    <span class="chip bg-cream-200 text-ink-soft ring-cream-400">
                      {{ monthDayLabel(item.assigned_date) }} {{ weekdayLabel(item.assigned_date) }}
                    </span>
                    <span class="chip" :class="statusMeta(item.status).badge">
                      <span class="h-1.5 w-1.5 rounded-full" :class="statusMeta(item.status).dot" />
                      {{ statusMeta(item.status).label }}
                    </span>
                  </div>
                  <p class="mt-1.5 line-clamp-2 text-sm leading-6 text-ink">{{ item.content }}</p>
                  <div class="mt-2 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      class="btn btn-success px-3.5 py-2 text-xs"
                      :disabled="actionId !== null"
                      @click="confirmItem(item)"
                    >
                      <span
                        v-if="actionId === item.id"
                        class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white"
                      />
                      <span v-else>✅</span>
                      确认完成
                    </button>
                    <button
                      type="button"
                      class="btn btn-danger px-3.5 py-2 text-xs"
                      :disabled="actionId !== null"
                      @click="reworkItem(item)"
                    >
                      <span v-if="actionId !== item.id">🔄</span>
                      退回重做
                    </button>
                  </div>
                </li>
              </ul>
            </div>
          </section>

          <div v-if="listLoading" class="space-y-3">
            <div v-for="index in 3" :key="index" class="card animate-pulse px-4 py-4">
              <div class="h-5 w-24 rounded-full bg-cream-300" />
              <div class="mt-3 h-3 w-full rounded-full bg-cream-200" />
              <div class="mt-2 h-3 w-2/3 rounded-full bg-cream-200" />
            </div>
          </div>

          <div
            v-else-if="listError"
            class="card flex flex-col items-center gap-3 px-5 py-10 text-center"
          >
            <span class="flex h-14 w-14 items-center justify-center rounded-2xl bg-berry-50 text-berry-600">
              <AppIcon name="alert" :size="26" :stroke-width="2.2" />
            </span>
            <p class="text-sm font-medium text-ink-soft">{{ listError }}</p>
            <button type="button" class="btn btn-ghost px-4 py-2" @click="loadHomeworks">
              <AppIcon name="refresh" :size="16" :stroke-width="2.2" />
              重新加载
            </button>
          </div>

          <div v-else-if="items.length === 0" class="card flex flex-col items-center gap-2 px-6 py-12 text-center">
            <MascotStar mood="sleepy" :size="128" />
            <p class="mt-1 text-base font-extrabold text-ink">这一天还没有作业</p>
            <p class="max-w-xs text-xs font-medium leading-5 text-ink-muted">
              把老师发的文字或截图粘贴到左侧，AI 会自动整理成孩子能看懂的作业卡片。
            </p>
            <button type="button" class="btn btn-sky mt-2 px-4 py-2.5" @click="openCreate">
              <AppIcon name="plus" :size="16" :stroke-width="2.4" />
              手动新建一条
            </button>
          </div>

          <div v-else class="space-y-3">
            <article v-for="item in items" :key="item.id" class="card overflow-hidden">
              <div class="flex items-start justify-between gap-3 px-4 pt-4">
                <div class="flex min-w-0 flex-wrap items-center gap-2">
                  <SubjectBadge :subject="item.subject" />
                  <span class="chip bg-cream-200 text-ink-soft ring-cream-400">{{ typeLabel(item.homework_type) }}</span>
                  <span class="text-xs font-medium text-ink-faint">截止 {{ monthDayLabel(item.due_date) }}</span>
                  <span v-if="isOverdue(item)" class="text-xs font-bold text-berry-700">已过截止</span>
                </div>
                <span class="chip shrink-0" :class="statusMeta(item.status).badge">
                  <span class="h-1.5 w-1.5 rounded-full" :class="statusMeta(item.status).dot" />
                  {{ statusMeta(item.status).label }}
                </span>
              </div>

              <p class="whitespace-pre-wrap px-4 pt-2.5 text-sm leading-6 text-ink">{{ item.content }}</p>

              <div v-if="mediaOf(item).length > 0" class="flex flex-wrap gap-2 px-4 pt-3">
                <button
                  v-for="(image, index) in mediaOf(item)"
                  :key="image.id"
                  type="button"
                  class="group relative h-16 w-16 overflow-hidden rounded-xl border-2 border-cream-400 transition hover:border-brand-300"
                  :aria-label="`查看原图 ${image.original_name}`"
                  @click="openItemLightbox(item, index)"
                >
                  <img
                    :src="image.url"
                    :alt="image.original_name"
                    class="h-full w-full object-cover"
                    loading="lazy"
                  />
                  <span class="absolute inset-0 flex items-center justify-center bg-[#5B4636]/0 text-white opacity-0 transition group-hover:bg-[#5B4636]/35 group-hover:opacity-100">
                    <AppIcon name="zoom-in" :size="16" :stroke-width="2.2" />
                  </span>
                </button>
              </div>

              <div class="mt-3 border-t-2 border-cream-200 px-4 py-2.5">
                <div class="flex flex-wrap items-center gap-2">
                  <button
                    v-if="item.status !== 'completed'"
                    type="button"
                    class="btn btn-success px-3.5 py-2 text-xs"
                    :disabled="actionId !== null"
                    @click="confirmItem(item)"
                  >
                    <span
                      v-if="actionId === item.id"
                      class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white"
                    />
                    <span v-else>✅</span>
                    确认完成
                  </button>
                  <button
                    type="button"
                    class="btn btn-danger px-3.5 py-2 text-xs"
                    :disabled="actionId !== null"
                    @click="reworkItem(item)"
                  >
                    <span v-if="actionId !== item.id">🔄</span>
                    退回重做
                  </button>
                  <span class="ml-auto text-[11px] font-medium text-ink-faint">
                    更新于 {{ formatTimestamp(item.updated_at) }}
                  </span>
                </div>
                <div class="mt-2 flex items-center justify-end gap-1">
                  <button type="button" class="link-btn" @click="openEdit(item)">
                    <AppIcon name="edit" :size="14" :stroke-width="2.2" />
                    编辑
                  </button>
                  <button type="button" class="link-btn hover:bg-berry-50 hover:text-berry-700" @click="askDelete(item)">
                    <AppIcon name="trash" :size="14" :stroke-width="2.2" />
                    删除
                  </button>
                </div>
              </div>
            </article>
          </div>
        </section>
      </div>
    </main>

    <HomeworkEditorModal
      v-if="editor"
      :key="editor.key"
      :mode="editor.mode"
      :item="editor.item"
      :prefill="editor.prefill"
      :default-date="editor.date"
      @close="editor = null"
      @saved="onEditorSaved"
    />

    <PairingCodeModal v-if="pairingOpen" @close="pairingOpen = false" />

    <ImageLightbox
      v-if="lightbox"
      :images="lightbox.images"
      :initial-index="lightbox.index"
      :caption="lightbox.caption"
      @close="lightbox = null"
    />

    <BaseModal
      v-if="deleteTarget"
      title="删除这条作业？"
      subtitle="删除后无法恢复，关联的配图也会一并清理。"
      @close="deleteTarget = null"
    >
      <div class="rounded-2xl border-2 border-cream-300 bg-cream-100 px-4 py-3">
        <p class="flex items-center gap-2">
          <SubjectBadge :subject="deleteSubject" />
          <span class="text-xs font-medium text-ink-muted">{{ deleteTypeLabel }}</span>
        </p>
        <p class="mt-2 line-clamp-3 text-sm leading-6 text-ink-soft">{{ deleteContent }}</p>
      </div>
      <template #footer>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-ghost px-4 py-2.5" @click="deleteTarget = null">取消</button>
          <button type="button" class="btn btn-danger px-5 py-2.5" :disabled="deleting" @click="confirmDelete">
            <span v-if="deleting" class="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
            {{ deleting ? '删除中…' : '确认删除' }}
          </button>
        </div>
      </template>
    </BaseModal>
  </div>
</template>
