<script setup lang="ts">
/** 家长口令登录页：调用 POST /api/auth/parent/login，成功后进入 /parent 工作台。 */
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError, errorMessage } from '../api/http'
import { toast } from '../composables/useToast'
import { session } from '../stores/session'
import AppIcon from '../components/AppIcon.vue'
import MascotStar from '../components/MascotStar.vue'

const router = useRouter()
const route = useRoute()

const password = ref('')
const showPassword = ref(false)
const submitting = ref(false)
const error = ref('')

function redirectTarget(): string {
  const target = typeof route.query.redirect === 'string' ? route.query.redirect : ''
  return target.startsWith('/parent') ? target : '/parent'
}

async function submit(): Promise<void> {
  if (submitting.value) return
  const value = password.value.trim()
  if (!value) {
    error.value = '请输入家长口令'
    return
  }

  submitting.value = true
  error.value = ''
  try {
    await session.login(value)
    toast.success('登录成功，欢迎回来')
    await router.replace(redirectTarget())
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      error.value = '口令错误，请重新输入'
    } else if (err instanceof ApiError && err.status === 429) {
      error.value = '尝试次数过多，请 5 分钟后再试'
    } else {
      error.value = errorMessage(err)
    }
    password.value = ''
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="flex min-h-screen items-center justify-center px-4 py-8 sm:py-10">
    <div
      class="grid w-full max-w-4xl overflow-hidden rounded-4xl border-2 border-cream-400 bg-cream-50 shadow-lift lg:grid-cols-2"
    >
      <!-- 欢迎区：暖空橙蓝渐变 + 小星仔 -->
      <aside
        class="relative hidden flex-col justify-between overflow-hidden bg-gradient-to-br from-[#DFF0FF] via-[#FFF1DC] to-[#FFDCB4] p-9 lg:flex"
      >
        <span class="pointer-events-none absolute -bottom-10 left-1/3 h-24 w-28 rounded-full bg-white/30" />
        <span class="pointer-events-none absolute right-10 top-24 h-3 w-3 rounded-full bg-[#FFD84D]" />
        <span class="pointer-events-none absolute left-8 bottom-24 h-2.5 w-2.5 rounded-full bg-planet-400/70" />

        <div class="relative">
          <span
            class="inline-flex items-center gap-1.5 rounded-full border-2 border-white/70 bg-white/60 px-3 py-1 text-xs font-bold text-[#B04F10]"
          >
            <AppIcon name="sparkles" :size="14" :stroke-width="2.2" />
            家长端 · PG-03
          </span>

          <div class="mt-6 flex items-end gap-2">
            <MascotStar mood="happy" :size="152" class="shrink-0 -ml-2" />
            <p class="mb-4 rounded-2xl border-2 border-white/80 bg-white/70 px-3 py-2 text-xs font-bold leading-5 text-ink-soft">
              今天也来<br />帮孩子收作业吧！
            </p>
          </div>

          <h1 class="mt-5 text-3xl font-extrabold leading-snug text-ink">
            作业小帮手<br />
            <span class="text-base font-bold text-ink-muted">把微信群里的作业，变成孩子能看懂的卡片</span>
          </h1>

          <ul class="mt-6 space-y-3 text-sm text-ink-soft">
            <li class="flex items-center gap-3 rounded-2xl border-2 border-white/70 bg-white/55 px-3 py-2.5">
              <span class="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#FFE8EC] text-[#E04560]">
                <AppIcon name="clipboard" :size="16" :stroke-width="2" />
              </span>
              <span class="leading-5">Ctrl+V 混贴微信文字与截图，一键整理成结构化作业</span>
            </li>
            <li class="flex items-center gap-3 rounded-2xl border-2 border-white/70 bg-white/55 px-3 py-2.5">
              <span class="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#E5F3FF] text-[#1D7CE0]">
                <AppIcon name="edit" :size="16" :stroke-width="2" />
              </span>
              <span class="leading-5">解析有偏差随时编辑，也能手动补录口头作业</span>
            </li>
            <li class="flex items-center gap-3 rounded-2xl border-2 border-white/70 bg-white/55 px-3 py-2.5">
              <span class="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#E3FAEF] text-[#159957]">
                <AppIcon name="qrcode" :size="16" :stroke-width="2" />
              </span>
              <span class="leading-5">生成平板配对码，孩子打开大屏就能看到今天的作业</span>
            </li>
          </ul>
        </div>

        <p class="relative mt-8 text-xs font-medium text-ink-muted">孩子端独立入口 /kid，不提供任何家长管理入口。</p>
      </aside>

      <div class="flex flex-col justify-center p-7 sm:p-10">
        <div class="flex items-center gap-2.5 lg:hidden">
          <MascotStar mood="happy" :size="52" />
          <div>
            <p class="text-base font-extrabold leading-tight text-ink">作业小帮手</p>
            <p class="text-xs font-medium text-ink-muted">家长端 · 作业小帮手</p>
          </div>
        </div>

        <div class="mt-7 lg:mt-0">
          <h2 class="text-2xl font-extrabold text-ink">家长口令登录</h2>
          <p class="mt-2 text-sm font-medium leading-6 text-ink-muted">
            家长口令用于保护作业数据，仅家长本人使用。登录状态将保留 30 天。
          </p>
        </div>

        <form class="mt-6 space-y-4" novalidate @submit.prevent="submit">
          <div>
            <label class="text-sm font-bold text-ink-soft" for="parent-password">家长口令</label>
            <div class="relative mt-2">
              <span class="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-brand-400">
                <AppIcon name="lock" :size="18" :stroke-width="2" />
              </span>
              <input
                id="parent-password"
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                class="field pl-10 pr-11"
                placeholder="请输入家长口令"
                autocomplete="current-password"
                maxlength="64"
                autofocus
              />
              <button
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 rounded-xl p-2 text-ink-faint transition hover:bg-cream-200 hover:text-ink-soft"
                :aria-label="showPassword ? '隐藏口令' : '显示口令'"
                @click="showPassword = !showPassword"
              >
                <AppIcon :name="showPassword ? 'eye-off' : 'eye'" :size="18" />
              </button>
            </div>
          </div>

          <div v-if="error" class="flex items-start gap-2 rounded-2xl border-2 border-berry-500/40 bg-berry-50 px-3.5 py-3 text-sm font-medium text-[#B22C40]">
            <AppIcon name="alert" :size="18" :stroke-width="2.2" class="mt-0.5 shrink-0" />
            <span class="leading-5">{{ error }}</span>
          </div>

          <button type="submit" class="btn btn-primary w-full py-3 text-base" :disabled="submitting">
            <span v-if="submitting" class="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
            {{ submitting ? '正在验证…' : '进入家长工作台' }}
          </button>
        </form>

        <p class="mt-6 rounded-2xl border-2 border-dashed border-cream-400 bg-cream-100 px-3.5 py-3 text-xs font-medium leading-5 text-ink-muted">
          口令由部署方在服务端
          <code class="rounded-md bg-white px-1.5 py-0.5 text-[11px] font-bold text-ink-soft">PARENT_PASSWORD</code>
          配置，忘记口令请联系部署家长端的管理员重置。
        </p>
      </div>
    </div>
  </div>
</template>
