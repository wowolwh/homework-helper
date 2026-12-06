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
import { createSubmission, deleteHomework, fetchHomeworks, retrySubmission } from '../api/parent'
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
import PairingCodeModal from '../components/PairingCodeModal.vue'
import { toast } from '../composables/useToast'
import { session } from '../stores/session'
import { monthDayLabel, formatTimestamp, shiftDate, todayString, weekdayLabel } from '../utils/date'
import { STATUS_ORDER, statusMeta, subjectTone, typeLabel } from '../utils/format'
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

const STATUS_ACCENT: Record<HomeworkStatus, string> = {
  pending: 'text-amber-600',
  waiting_confirm: 'text-sky-600',
  completed: 'text-emerald-600',
  rework: 'text-rose-600',
}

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
})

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
    <header class="sticky top-0 z-30 border-b border-slate-200/70 bg-white/85 backdrop-blur">
      <div class="mx-auto flex max-w-7xl flex-wrap items-center gap-x-2 gap-y-2 px-4 py-2.5 sm:px-6">
        <div class="order-1 flex items-center gap-2.5">
          <span class="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-600 text-white shadow-sm">
            <AppIcon name="book" :size="22" />
          </span>
          <div class="leading-tight">
            <p class="text-sm font-semibold text-slate-900">
              作业小帮手<span class="hidden sm:inline"> · 家长工作台</span>
            </p>
            <p class="hidden text-[11px] text-slate-500 sm:block">整理作业 · 核对清单 · 生成平板配对码</p>
          </div>
        </div>

        <div class="order-2 ml-auto flex items-center gap-1.5 sm:order-3 sm:ml-0">
          <button type="button" class="btn btn-primary px-3 py-2" @click="openCreate">
            <AppIcon name="plus" :size="16" />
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
            <AppIcon name="qrcode" :size="16" />
            <span class="hidden sm:inline">平板配对码</span>
          </button>
          <button
            type="button"
            class="btn btn-ghost px-2.5 py-2 text-slate-500"
            aria-label="退出登录"
            title="退出登录"
            @click="logout"
          >
            <AppIcon name="logout" :size="16" />
          </button>
        </div>

        <div class="order-3 w-full sm:order-2 sm:ml-auto sm:w-auto">
          <div class="flex w-full items-center gap-1 rounded-xl bg-slate-100/80 p-1 sm:w-auto">
            <button
              type="button"
              class="btn h-8 w-8 shrink-0 text-slate-500 hover:bg-white hover:text-slate-900"
              aria-label="前一天"
              @click="stepDate(-1)"
            >
              <AppIcon name="chevron-left" :size="16" />
            </button>
            <label
              class="relative flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-lg bg-white px-2.5 py-1.5 text-sm font-medium text-slate-700 ring-1 ring-slate-200 transition hover:ring-brand-300 sm:flex-none sm:justify-start"
            >
              <AppIcon name="calendar" :size="15" class="text-slate-400" />
              <span>{{ dateLabel }}</span>
              <span v-if="isToday" class="chip bg-brand-50 px-1.5 py-0 text-[10px] text-brand-700 ring-brand-100">今天</span>
              <input
                v-model="selectedDate"
                type="date"
                class="absolute inset-0 h-full w-full cursor-pointer opacity-0"
                aria-label="选择作业日期"
              />
            </label>
            <button
              type="button"
              class="btn h-8 w-8 shrink-0 text-slate-500 hover:bg-white hover:text-slate-900"
              aria-label="后一天"
              @click="stepDate(1)"
            >
              <AppIcon name="chevron-right" :size="16" />
            </button>
          </div>
        </div>
      </div>
    </header>

    <main class="mx-auto max-w-7xl px-4 py-5 sm:px-6 lg:py-7">
      <div class="grid gap-5 lg:grid-cols-[minmax(0,430px)_minmax(0,1fr)] lg:items-start">
        <!-- 快速投喂 -->
        <section class="card lg:sticky lg:top-[88px]">
          <header class="border-b border-slate-100 px-5 py-4">
            <h2 class="flex items-center gap-2 text-base font-semibold text-slate-900">
              <AppIcon name="sparkles" :size="18" class="text-brand-600" />
              快速投喂
            </h2>
            <p class="mt-1 text-xs leading-5 text-slate-500">
              直接 <kbd class="rounded bg-slate-100 px-1 py-0.5 font-sans text-[10px] text-slate-600">Ctrl</kbd> +
              <kbd class="rounded bg-slate-100 px-1 py-0.5 font-sans text-[10px] text-slate-600">V</kbd>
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
              class="mt-3 rounded-xl border border-dashed p-2.5 transition"
              :class="dragActive ? 'border-brand-400 bg-brand-50/70' : 'border-slate-200 bg-slate-50/70'"
              @dragover.prevent="dragActive = true"
              @dragleave.prevent="dragActive = false"
              @drop.prevent="onDrop"
            >
              <div v-if="pendingImages.length > 0" class="flex flex-wrap gap-2">
                <div v-for="image in pendingImages" :key="image.key" class="group relative h-20 w-20">
                  <img
                    :src="image.url"
                    :alt="image.file.name"
                    class="h-full w-full rounded-lg object-cover ring-1 ring-slate-200"
                  />
                  <button
                    type="button"
                    class="absolute -right-1.5 -top-1.5 rounded-full bg-slate-900 p-1 text-white shadow-md transition hover:bg-rose-600"
                    aria-label="移除这张图片"
                    @click="removePending(image.key)"
                  >
                    <AppIcon name="close" :size="11" :stroke-width="2.6" />
                  </button>
                </div>
              </div>

              <div class="flex flex-wrap items-center justify-between gap-2" :class="pendingImages.length ? 'mt-2' : ''">
                <p class="text-xs text-slate-500">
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
              <AppIcon v-else name="sparkles" :size="18" />
              {{ submitting ? 'AI 解析中，请稍候…' : '智能整理提交' }}
            </button>

            <p v-if="feedError" class="mt-2 text-xs leading-5 text-rose-600">{{ feedError }}</p>

            <div v-if="failure" class="mt-4 rounded-xl bg-amber-50 p-3.5 ring-1 ring-amber-200">
              <div class="flex gap-2.5">
                <AppIcon name="alert" :size="18" class="mt-0.5 shrink-0 text-amber-600" />
                <div class="min-w-0 flex-1">
                  <p class="text-sm font-medium text-amber-900">
                    {{ failure.submission.parse_status === 'empty' ? '没识别出明确的作业条目' : '这次 AI 解析没成功' }}
                  </p>
                  <p class="mt-1 text-xs leading-5 text-amber-800">
                    {{ failure.submission.error_message || '原文与截图都已保留，可以修改文字后重试，或直接转为手动新建。' }}
                  </p>

                  <div v-if="failure.media_files.length > 0" class="mt-2.5 flex flex-wrap gap-1.5">
                    <button
                      v-for="(image, index) in failure.media_files"
                      :key="image.id"
                      type="button"
                      class="h-12 w-12 overflow-hidden rounded-lg ring-1 ring-amber-200 transition hover:ring-amber-400"
                      :aria-label="`查看 ${image.original_name}`"
                      @click="openFailureLightbox(index)"
                    >
                      <img :src="image.url" :alt="image.original_name" class="h-full w-full object-cover" loading="lazy" />
                    </button>
                  </div>

                  <div class="mt-3 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      class="btn bg-white px-3 py-2 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-300 hover:bg-amber-100"
                      :disabled="retrying"
                      @click="retryParse"
                    >
                      <span v-if="retrying" class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-amber-300 border-t-amber-700" />
                      <AppIcon v-else name="refresh" :size="14" />
                      {{ retrying ? '重试中…' : '重试解析' }}
                    </button>
                    <button
                      type="button"
                      class="btn bg-amber-800 px-3 py-2 text-xs font-medium text-white hover:bg-amber-900"
                      @click="convertToManual"
                    >
                      <AppIcon name="edit" :size="14" />
                      转为手动新建
                    </button>
                    <button type="button" class="link-btn text-amber-700" @click="failure = null">忽略</button>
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
              <h2 class="text-lg font-semibold text-slate-900">{{ dateLabel }} 的作业</h2>
              <p class="mt-0.5 text-xs text-slate-500">
                共 {{ items.length }} 条 · 同时展示未完成的周作业
              </p>
            </div>
            <div class="flex items-center gap-1.5">
              <button v-if="!isToday" type="button" class="link-btn" @click="selectedDate = todayString()">
                回到今天
              </button>
              <button
                type="button"
                class="btn btn-ghost px-2.5 py-2 text-slate-500"
                :disabled="listLoading"
                aria-label="刷新列表"
                @click="loadHomeworks"
              >
                <AppIcon name="refresh" :size="16" :class="listLoading ? 'animate-spin' : ''" />
              </button>
            </div>
          </div>

          <div class="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div v-for="status in STATUS_ORDER" :key="status" class="card px-3.5 py-2.5">
              <p class="text-xs text-slate-500">{{ statusMeta(status).label }}</p>
              <p class="mt-0.5 text-xl font-semibold tabular-nums" :class="STATUS_ACCENT[status]">
                {{ statusCounts[status] }}
              </p>
            </div>
          </div>

          <div v-if="listLoading" class="space-y-3">
            <div v-for="index in 3" :key="index" class="card animate-pulse px-4 py-4">
              <div class="h-4 w-24 rounded bg-slate-100" />
              <div class="mt-3 h-3 w-full rounded bg-slate-100" />
              <div class="mt-2 h-3 w-2/3 rounded bg-slate-100" />
            </div>
          </div>

          <div
            v-else-if="listError"
            class="card flex flex-col items-center gap-3 px-5 py-10 text-center"
          >
            <AppIcon name="alert" :size="26" class="text-rose-500" />
            <p class="text-sm text-slate-600">{{ listError }}</p>
            <button type="button" class="btn btn-ghost px-4 py-2" @click="loadHomeworks">
              <AppIcon name="refresh" :size="16" />
              重新加载
            </button>
          </div>

          <div v-else-if="items.length === 0" class="card flex flex-col items-center gap-3 px-6 py-14 text-center">
            <span class="flex h-16 w-16 items-center justify-center rounded-2xl bg-brand-50 text-brand-500">
              <AppIcon name="book" :size="30" />
            </span>
            <p class="text-base font-medium text-slate-800">这一天还没有作业</p>
            <p class="max-w-xs text-xs leading-5 text-slate-500">
              把老师发的文字或截图粘贴到左侧，AI 会自动整理成孩子能看懂的作业卡片。
            </p>
            <button type="button" class="btn btn-soft mt-1 px-4 py-2.5" @click="openCreate">
              <AppIcon name="plus" :size="16" />
              手动新建一条
            </button>
          </div>

          <div v-else class="space-y-3">
            <article v-for="item in items" :key="item.id" class="card overflow-hidden">
              <div class="flex items-start justify-between gap-3 px-4 pt-4">
                <div class="flex min-w-0 flex-wrap items-center gap-2">
                  <span class="chip" :class="subjectTone(item.subject)">{{ item.subject }}</span>
                  <span class="chip bg-slate-50 text-slate-600 ring-slate-200">{{ typeLabel(item.homework_type) }}</span>
                  <span class="text-xs text-slate-400">截止 {{ monthDayLabel(item.due_date) }}</span>
                  <span v-if="isOverdue(item)" class="text-xs font-medium text-rose-500">已过截止</span>
                </div>
                <span class="chip shrink-0" :class="statusMeta(item.status).badge">
                  <span class="h-1.5 w-1.5 rounded-full" :class="statusMeta(item.status).dot" />
                  {{ statusMeta(item.status).label }}
                </span>
              </div>

              <p class="whitespace-pre-wrap px-4 pt-2 text-sm leading-6 text-slate-800">{{ item.content }}</p>

              <div v-if="mediaOf(item).length > 0" class="flex flex-wrap gap-2 px-4 pt-3">
                <button
                  v-for="(image, index) in mediaOf(item)"
                  :key="image.id"
                  type="button"
                  class="group relative h-16 w-16 overflow-hidden rounded-lg ring-1 ring-slate-200 transition hover:ring-brand-400"
                  :aria-label="`查看原图 ${image.original_name}`"
                  @click="openItemLightbox(item, index)"
                >
                  <img
                    :src="image.url"
                    :alt="image.original_name"
                    class="h-full w-full object-cover"
                    loading="lazy"
                  />
                  <span class="absolute inset-0 flex items-center justify-center bg-slate-900/0 text-white opacity-0 transition group-hover:bg-slate-900/35 group-hover:opacity-100">
                    <AppIcon name="zoom-in" :size="16" />
                  </span>
                </button>
              </div>

              <div class="mt-3 flex items-center justify-between gap-2 border-t border-slate-100 px-4 py-2.5">
                <span class="text-[11px] text-slate-400">更新于 {{ formatTimestamp(item.updated_at) }}</span>
                <div class="flex items-center gap-1">
                  <button type="button" class="link-btn" @click="openEdit(item)">
                    <AppIcon name="edit" :size="14" />
                    编辑
                  </button>
                  <button type="button" class="link-btn hover:bg-rose-50 hover:text-rose-600" @click="askDelete(item)">
                    <AppIcon name="trash" :size="14" />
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
      <div class="rounded-xl bg-slate-50 px-4 py-3 ring-1 ring-slate-100">
        <p class="flex items-center gap-2">
          <span class="chip" :class="subjectTone(deleteSubject)">{{ deleteSubject }}</span>
          <span class="text-xs text-slate-500">{{ deleteTypeLabel }}</span>
        </p>
        <p class="mt-2 line-clamp-3 text-sm leading-6 text-slate-700">{{ deleteContent }}</p>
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
