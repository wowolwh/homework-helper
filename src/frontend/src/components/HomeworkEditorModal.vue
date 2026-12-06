<script setup lang="ts">
/** PG-04 作业编辑与手动新建弹层：科目快捷选择 + 自定义、类型/日期、配图增删与补传。 */
import { computed, ref, watch } from 'vue'

import { ApiError, errorMessage } from '../api/http'
import { createHomework, updateHomework, uploadMedia } from '../api/parent'
import type { HomeworkItem, HomeworkPayload, HomeworkType, MediaFile } from '../api/types'
import { toast } from '../composables/useToast'
import { todayString } from '../utils/date'
import { pickImageFiles } from '../utils/image'
import { QUICK_SUBJECTS } from '../utils/format'
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'
import ImageLightbox from './ImageLightbox.vue'
import SubjectBadge from './SubjectBadge.vue'

const MAX_MEDIA = 20
const UPLOAD_BATCH = 9

const TYPE_OPTIONS: { value: HomeworkType; label: string }[] = [
  { value: 'daily', label: '今日作业' },
  { value: 'weekly', label: '周作业' },
]

const props = withDefaults(
  defineProps<{
    mode?: 'create' | 'edit'
    item?: HomeworkItem | null
    prefill?: { content?: string; media?: MediaFile[]; subject?: string } | null
    defaultDate?: string
  }>(),
  { mode: 'create', item: null, prefill: null, defaultDate: () => todayString() },
)

const emit = defineEmits<{ close: []; saved: [item: HomeworkItem] }>()

const editing = computed(() => props.mode === 'edit' && props.item !== null)
const initialSubject = props.item?.subject ?? props.prefill?.subject ?? ''

function isQuickSubject(value: string): boolean {
  return (QUICK_SUBJECTS as readonly string[]).includes(value)
}

const subject = ref(initialSubject)
const customMode = ref(initialSubject !== '' && !isQuickSubject(initialSubject))
const customSubject = ref(customMode.value ? initialSubject : '')

const content = ref(props.item?.content ?? props.prefill?.content ?? '')
const homeworkType = ref<HomeworkType>(props.item?.homework_type ?? 'daily')
const assignedDate = ref(props.item?.assigned_date ?? props.defaultDate)
const dueDate = ref(props.item?.due_date ?? props.defaultDate)
const media = ref<MediaFile[]>([...(props.item?.media_files ?? props.prefill?.media ?? [])])

const saving = ref(false)
const uploading = ref(false)
const submitted = ref(false)
const error = ref('')
const lightboxIndex = ref<number | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)

const selectedSubject = computed(() => (customMode.value ? customSubject.value.trim() : subject.value.trim()))

const subjectError = computed(() => (selectedSubject.value ? '' : '请选择或填写科目'))
const contentError = computed(() => (content.value.trim() ? '' : '请填写作业内容'))
const dateError = computed(() =>
  assignedDate.value && dueDate.value && dueDate.value < assignedDate.value
    ? '截止日期不能早于布置日期'
    : '',
)

const dialogTitle = computed(() => (editing.value ? '编辑作业' : '手动新建作业'))
const dialogSubtitle = computed(() => {
  if (editing.value) return '修改后保存会覆盖该条作业的文本与配图顺序。'
  if (props.prefill?.content || (props.prefill?.media?.length ?? 0) > 0) {
    return `已带入投喂原文与 ${media.value.length} 张图片，补全科目即可保存。`
  }
  return '用于补录口头作业，或解析结果不理想时手工录入。'
})

const showSubjectError = computed(() => submitted.value && subjectError.value !== '')
const showContentError = computed(() => submitted.value && contentError.value !== '')

watch(assignedDate, (value) => {
  if (dueDate.value < value) dueDate.value = value
})

function selectQuick(name: string): void {
  customMode.value = false
  subject.value = name
}

function enableCustom(): void {
  customMode.value = true
  if (!customSubject.value && subject.value && !isQuickSubject(subject.value)) {
    customSubject.value = subject.value
  }
}

function openFilePicker(): void {
  fileInput.value?.click()
}

async function addFiles(files: File[]): Promise<void> {
  if (files.length === 0) return
  const picked = pickImageFiles(files)
  if (picked.rejected.length > 0) toast.error(picked.rejected[0]!)
  if (picked.accepted.length === 0) return

  const room = MAX_MEDIA - media.value.length
  if (room <= 0) {
    toast.info(`单条作业最多绑定 ${MAX_MEDIA} 张图片`)
    return
  }
  const queue = picked.accepted.slice(0, room)

  uploading.value = true
  error.value = ''
  try {
    for (let start = 0; start < queue.length; start += UPLOAD_BATCH) {
      const chunk = queue.slice(start, start + UPLOAD_BATCH)
      const result = await uploadMedia(chunk)
      media.value = [...media.value, ...result.items]
    }
  } catch (err) {
    error.value = errorMessage(err)
    if (err instanceof ApiError && err.status === 401) toast.error('登录已失效，请重新登录')
  } finally {
    uploading.value = false
  }
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = input.files ? Array.from(input.files) : []
  input.value = ''
  void addFiles(files)
}

function removeMedia(id: number): void {
  media.value = media.value.filter((file) => file.id !== id)
}

async function save(): Promise<void> {
  submitted.value = true
  error.value = ''

  if (subjectError.value || contentError.value || dateError.value) {
    toast.error(subjectError.value || contentError.value || dateError.value)
    return
  }
  if (saving.value) return

  const payload: HomeworkPayload = {
    subject: selectedSubject.value,
    content: content.value.trim(),
    homework_type: homeworkType.value,
    assigned_date: assignedDate.value,
    due_date: dueDate.value || assignedDate.value,
    media_file_ids: media.value.map((file) => file.id),
  }

  saving.value = true
  try {
    const saved = props.item
      ? await updateHomework(props.item.id, payload)
      : await createHomework(payload)
    toast.success(props.item ? '作业已更新' : '作业已创建')
    emit('saved', saved)
  } catch (err) {
    error.value = errorMessage(err)
    if (err instanceof ApiError && err.status === 401) toast.error('登录已失效，请重新登录')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <BaseModal :title="dialogTitle" :subtitle="dialogSubtitle" size="lg" @close="emit('close')">
    <form id="homework-editor" class="space-y-5" novalidate @submit.prevent="save">
      <section>
        <div class="flex items-baseline justify-between">
          <label class="text-sm font-bold text-ink-soft">科目 <span class="text-berry-600">*</span></label>
          <span v-if="showSubjectError" class="text-xs font-medium text-berry-700">{{ subjectError }}</span>
        </div>
        <div class="mt-2.5 flex flex-wrap gap-2">
          <button
            v-for="name in QUICK_SUBJECTS"
            :key="name"
            type="button"
            class="rounded-full transition"
            :class="
              !customMode && subject === name
                ? 'ring-2 ring-brand-400 ring-offset-2 ring-offset-cream-50'
                : 'ring-0'
            "
            @click="selectQuick(name)"
          >
            <SubjectBadge :subject="name" size="md" />
          </button>
          <button
            type="button"
            class="chip border-2 border-cream-400 bg-cream-100 px-3 py-1.5 text-sm text-ink-soft transition hover:bg-cream-200"
            :class="customMode ? 'ring-2 ring-brand-400 ring-offset-2 ring-offset-cream-50' : 'ring-0'"
            @click="enableCustom"
          >
            <AppIcon name="edit" :size="14" :stroke-width="2.2" />
            自定义
          </button>
        </div>
        <input
          v-if="customMode"
          v-model="customSubject"
          class="field mt-2.5"
          type="text"
          maxlength="50"
          placeholder="输入科目名称，如 书法 / 劳动 / 科学实验"
          autocomplete="off"
        />
      </section>

      <section>
        <div class="flex items-baseline justify-between">
          <label class="text-sm font-bold text-ink-soft" for="homework-content">
            作业内容 <span class="text-berry-600">*</span>
          </label>
          <span class="text-xs font-medium text-ink-faint">{{ content.length }} / 2000</span>
        </div>
        <textarea
          id="homework-content"
          v-model="content"
          class="field mt-2 min-h-[120px] resize-y leading-6"
          maxlength="2000"
          placeholder="例如：背诵《静夜思》并默写生字，家长签字"
        />
        <p v-if="showContentError" class="mt-1 text-xs font-medium text-berry-700">{{ contentError }}</p>
      </section>

      <section class="grid gap-4 sm:grid-cols-2">
        <div>
          <span class="text-sm font-bold text-ink-soft">作业类型</span>
          <div class="mt-2 flex rounded-full border-2 border-cream-400 bg-cream-100 p-1">
            <button
              v-for="option in TYPE_OPTIONS"
              :key="option.value"
              type="button"
              class="flex-1 rounded-full px-3 py-1.5 text-sm font-bold transition"
              :class="
                homeworkType === option.value
                  ? 'bg-white text-brand-700 shadow-sm'
                  : 'text-ink-muted hover:text-ink'
              "
              @click="homeworkType = option.value"
            >
              {{ option.label }}
            </button>
          </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="text-sm font-bold text-ink-soft" for="assigned-date">布置日期</label>
            <input id="assigned-date" v-model="assignedDate" class="field mt-2" type="date" />
          </div>
          <div>
            <label class="text-sm font-bold text-ink-soft" for="due-date">截止日期</label>
            <input id="due-date" v-model="dueDate" class="field mt-2" type="date" :min="assignedDate" />
          </div>
        </div>
        <p v-if="dateError" class="text-xs font-medium text-berry-700 sm:col-span-2">{{ dateError }}</p>
      </section>

      <section>
        <div class="flex items-baseline justify-between">
          <span class="text-sm font-bold text-ink-soft">配图</span>
          <span class="text-xs font-medium text-ink-faint">{{ media.length }} / {{ MAX_MEDIA }} 张</span>
        </div>
        <div class="mt-2.5 flex flex-wrap gap-2.5">
          <div v-for="(file, index) in media" :key="file.id" class="group relative h-20 w-20">
            <button
              type="button"
              class="h-full w-full overflow-hidden rounded-2xl border-2 border-cream-400 transition hover:border-brand-300"
              :aria-label="`查看 ${file.original_name}`"
              @click="lightboxIndex = index"
            >
              <img :src="file.url" :alt="file.original_name" class="h-full w-full object-cover" loading="lazy" />
            </button>
            <button
              type="button"
              class="absolute -right-1.5 -top-1.5 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white bg-berry-500 text-white shadow-md transition hover:bg-berry-700"
              aria-label="移除这张图片"
              @click="removeMedia(file.id)"
            >
              <AppIcon name="close" :size="12" :stroke-width="2.4" />
            </button>
          </div>

          <button
            type="button"
            class="flex h-20 w-20 flex-col items-center justify-center gap-1 rounded-2xl border-2 border-dashed border-cream-400 bg-cream-100/70 text-ink-faint transition hover:border-brand-400 hover:bg-brand-50 hover:text-brand-600 disabled:opacity-60"
            :disabled="uploading || media.length >= MAX_MEDIA"
            @click="openFilePicker"
          >
            <span v-if="uploading" class="h-5 w-5 animate-spin rounded-full border-[3px] border-cream-300 border-t-brand-500" />
            <AppIcon v-else name="plus" :size="20" :stroke-width="2.4" />
            <span class="text-[11px] font-bold">{{ uploading ? '上传中' : '添加图片' }}</span>
          </button>
        </div>
        <p class="mt-2 text-xs font-medium text-ink-faint">支持 JPG / PNG / WEBP / GIF，单张不超过 10MB；点击缩略图可看原图。</p>
        <input ref="fileInput" type="file" class="hidden" accept="image/*" multiple @change="onFileChange" />
      </section>

      <div v-if="error" class="flex items-start gap-2 rounded-2xl border-2 border-berry-500/40 bg-berry-50 px-3.5 py-3 text-sm font-medium text-[#B22C40]">
        <AppIcon name="alert" :size="18" :stroke-width="2.2" class="mt-0.5 shrink-0" />
        <span class="leading-5">{{ error }}</span>
      </div>
    </form>

    <template #footer>
      <div class="flex items-center justify-between gap-3">
        <p class="hidden text-xs font-medium text-ink-faint sm:block">带 <span class="text-berry-600">*</span> 为必填项</p>
        <div class="flex flex-1 justify-end gap-2">
          <button type="button" class="btn btn-ghost px-4 py-2.5" @click="emit('close')">取消</button>
          <button type="submit" form="homework-editor" class="btn btn-primary px-5 py-2.5" :disabled="saving">
            <span v-if="saving" class="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
            {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </template>
  </BaseModal>

  <ImageLightbox
    v-if="lightboxIndex !== null"
    :images="media"
    :initial-index="lightboxIndex ?? 0"
    caption="作业配图"
    @close="lightboxIndex = null"
  />
</template>
