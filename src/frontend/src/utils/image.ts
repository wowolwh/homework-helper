/** 剪贴板与本地图片选取工具：从粘贴板/拖拽中提取图片并做前端预校验。 */

export const ACCEPTED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif']

/** 与后端 `media_service` 保持一致的 10MB 上限。 */
export const MAX_IMAGE_BYTES = 10 * 1024 * 1024

export interface ImagePickResult {
  accepted: File[]
  /** 被拒绝文件的可读原因，用于页面提示。 */
  rejected: string[]
}

function isImageFile(file: File): boolean {
  if (file.type.startsWith('image/')) return true
  return /\.(jpe?g|png|webp|gif)$/i.test(file.name)
}

/** 统一校验 MIME 与大小；`strictType` 用于后端明确只收四种格式的场景。 */
export function pickImageFiles(files: Iterable<File>): ImagePickResult {
  const accepted: File[] = []
  const rejected: string[] = []

  for (const file of files) {
    if (!isImageFile(file)) {
      rejected.push(`${file.name || '图片'}：不是支持的图片格式`)
      continue
    }
    if (!ACCEPTED_IMAGE_TYPES.includes(file.type)) {
      rejected.push(`${file.name || '图片'}：仅支持 JPG / PNG / WEBP / GIF`)
      continue
    }
    if (file.size > MAX_IMAGE_BYTES) {
      rejected.push(`${file.name || '图片'}：超过 10MB 限制`)
      continue
    }
    accepted.push(file)
  }

  return { accepted, rejected }
}

/** 从 `paste` 事件的剪贴板数据中提取截图（微信截图 / 系统截图均为图片文件项）。 */
export function imageFilesFromDataTransfer(data: DataTransfer | null): File[] {
  if (!data) return []
  const files: File[] = []

  if (data.items && data.items.length > 0) {
    for (const item of Array.from(data.items)) {
      if (item.kind !== 'file') continue
      const file = item.getAsFile()
      if (file && isImageFile(file)) files.push(file)
    }
  }

  if (files.length === 0 && data.files && data.files.length > 0) {
    for (const file of Array.from(data.files)) {
      if (isImageFile(file)) files.push(file)
    }
  }

  // 同一张图可能在 items 与 files 中重复出现（相同 name/size/lastModified）
  const unique = new Map<string, File>()
  for (const file of files) {
    const key = `${file.name}|${file.size}|${file.lastModified}`
    if (!unique.has(key)) unique.set(key, file)
  }
  return [...unique.values()]
}

export function createPreviewUrl(file: File): string {
  return URL.createObjectURL(file)
}

export function releasePreviewUrl(url: string): void {
  if (url.startsWith('blob:')) URL.revokeObjectURL(url)
}
