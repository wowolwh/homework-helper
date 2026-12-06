/**
 * 极简 fetch 封装：统一 `credentials: 'include'`（经 Vite 代理后与后端同源）、
 * JSON 解析与 FastAPI 错误信息提取（`detail` 字符串或 422 校验数组）。
 */

const API_BASE = '/api'

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

interface ValidationDetail {
  msg?: unknown
  loc?: unknown
}

function detailToText(detail: unknown): string | null {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const messages = detail
      .map((entry) => {
        if (typeof entry === 'string') return entry
        if (entry && typeof entry === 'object') {
          const { msg, loc } = entry as ValidationDetail
          if (typeof msg === 'string') {
            const field = Array.isArray(loc)
              ? loc.filter((part) => part !== 'body').join('.')
              : ''
            return field ? `${field}：${msg}` : msg
          }
        }
        return ''
      })
      .filter((text) => text.length > 0)
    return messages.length > 0 ? messages.join('；') : null
  }
  return null
}

function extractMessage(payload: unknown, status: number): string {
  if (typeof payload === 'string' && payload.trim()) return payload.trim()
  if (payload && typeof payload === 'object') {
    const record = payload as Record<string, unknown>
    const fromDetail = detailToText(record.detail)
    if (fromDetail) return fromDetail
    if (typeof record.message === 'string' && record.message.trim()) {
      return record.message.trim()
    }
  }
  return `请求失败（HTTP ${status}）`
}

async function readPayload(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text) as unknown
  } catch {
    return text
  }
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      credentials: 'include',
      ...init,
    })
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error)
    throw new ApiError(`网络异常，请确认后端服务已启动（${reason}）`, 0)
  }

  const payload = await readPayload(response)
  if (!response.ok) {
    throw new ApiError(extractMessage(payload, response.status), response.status)
  }
  return payload as T
}

export function getJson<T>(path: string): Promise<T> {
  return request<T>(path, { method: 'GET', headers: { Accept: 'application/json' } })
}

export function postJson<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

export function putJson<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: 'PUT',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function deleteJson<T>(path: string): Promise<T> {
  return request<T>(path, { method: 'DELETE', headers: { Accept: 'application/json' } })
}

export function postForm<T>(path: string, form: FormData): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { Accept: 'application/json' },
    body: form,
  })
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return '操作失败，请稍后再试'
}
