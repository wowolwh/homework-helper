/** 轻量全局提示（Toast）：模块级单例，任何组件都可直接调用。 */

import { readonly, ref } from 'vue'

export type ToastTone = 'success' | 'error' | 'info'

export interface ToastItem {
  id: number
  message: string
  tone: ToastTone
}

const items = ref<ToastItem[]>([])
const timers = new Map<number, ReturnType<typeof setTimeout>>()
let seed = 0

function dismiss(id: number): void {
  items.value = items.value.filter((item) => item.id !== id)
  const timer = timers.get(id)
  if (timer) {
    clearTimeout(timer)
    timers.delete(id)
  }
}

function push(message: string, tone: ToastTone, duration = 3200): void {
  const text = message.trim()
  if (!text) return
  const id = ++seed
  items.value = [...items.value.slice(-2), { id, message: text, tone }]
  timers.set(
    id,
    setTimeout(() => dismiss(id), duration),
  )
}

export const toasts = readonly(items)

export const toast = {
  success: (message: string) => push(message, 'success'),
  error: (message: string, duration = 4200) => push(message, 'error', duration),
  info: (message: string) => push(message, 'info'),
  dismiss,
}
