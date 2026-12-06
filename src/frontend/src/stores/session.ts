/** 会话状态（家长口令 Cookie 的角色缓存），供路由守卫与页面共用。 */

import { computed, reactive } from 'vue'

import { fetchSession, loginAsParent, logoutParent } from '../api/parent'
import type { Role } from '../api/types'

interface SessionState {
  role: Role | null
  loaded: boolean
}

const state = reactive<SessionState>({ role: null, loaded: false })
let inflight: Promise<void> | null = null

/** 拉取 `GET /api/auth/me`；`force` 用于登录/登出后强制刷新。 */
function load(force = false): Promise<void> {
  if (state.loaded && !force) return Promise.resolve()
  if (inflight) return inflight

  inflight = fetchSession()
    .then((info) => {
      state.role = info.role
    })
    .catch(() => {
      // 后端不可用或网络异常时按未登录处理，由页面提示用户
      state.role = null
    })
    .finally(() => {
      state.loaded = true
      inflight = null
    })

  return inflight
}

export const session = {
  state,
  isParent: computed(() => state.role === 'parent'),
  isLoaded: computed(() => state.loaded),
  load,

  async ensureParent(): Promise<boolean> {
    await load()
    return state.role === 'parent'
  },

  async login(password: string): Promise<void> {
    await loginAsParent(password)
    state.role = 'parent'
    state.loaded = true
  },

  async logout(): Promise<void> {
    try {
      await logoutParent()
    } finally {
      state.role = null
      state.loaded = true
    }
  },

  /** 仅本地清理（例如接口返回 401 时），不再请求后端。 */
  reset(): void {
    state.role = null
    state.loaded = true
  },
}
