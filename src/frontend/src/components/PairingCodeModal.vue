<script setup lang="ts">
/** PG-03 顶部“平板配对码”弹窗：完整配对链接 + 一键复制 + 本地渲染二维码。 */
import QRCode from 'qrcode'
import { onMounted, ref } from 'vue'

import { fetchKidPairing } from '../api/parent'
import { errorMessage } from '../api/http'
import { toast } from '../composables/useToast'
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'
import MascotStar from './MascotStar.vue'

const emit = defineEmits<{ close: [] }>()

const loading = ref(true)
const error = ref('')
const qrDataUrl = ref('')
const pairingUrl = ref('')
const token = ref('')
const copied = ref(false)

async function renderQr(text: string): Promise<void> {
  qrDataUrl.value = await QRCode.toDataURL(text, {
    margin: 1,
    width: 512,
    errorCorrectionLevel: 'M',
    color: { dark: '#3B2F2F', light: '#FFFFFF' },
  })
}

async function loadPairing(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const info = await fetchKidPairing()
    token.value = info.token
    pairingUrl.value = `${window.location.origin}${info.pairing_path}`
    await renderQr(pairingUrl.value)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

function fallbackCopy(text: string): boolean {
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', 'readonly')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  let ok = false
  try {
    ok = document.execCommand('copy')
  } catch {
    ok = false
  }
  document.body.removeChild(area)
  return ok
}

async function copyLink(): Promise<void> {
  if (!pairingUrl.value) return
  let ok = false
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(pairingUrl.value)
      ok = true
    }
  } catch {
    ok = false
  }
  if (!ok) ok = fallbackCopy(pairingUrl.value)

  if (!ok) {
    toast.error('复制失败，请长按或手动选中链接复制')
    return
  }
  copied.value = true
  window.setTimeout(() => {
    copied.value = false
  }, 2000)
}

onMounted(loadPairing)
</script>

<template>
  <BaseModal
    title="平板配对码"
    subtitle="用希沃平板浏览器打开下面的链接（或扫码）即可完成配对，孩子端 M2 上线后自动生效。"
    size="md"
    @close="emit('close')"
  >
    <div v-if="loading" class="flex flex-col items-center gap-2 py-8">
      <MascotStar mood="thinking" :size="104" />
      <span class="h-7 w-7 animate-spin rounded-full border-[3px] border-cream-300 border-t-brand-500" />
      <p class="text-sm font-medium text-ink-muted">正在获取配对信息…</p>
    </div>

    <div v-else-if="error" class="flex flex-col items-center gap-3 rounded-2xl border-2 border-berry-500/35 bg-berry-50 px-4 py-8 text-center">
      <AppIcon name="alert" :size="26" :stroke-width="2.2" class="text-berry-600" />
      <p class="text-sm font-medium text-[#B22C40]">{{ error }}</p>
      <button type="button" class="btn btn-ghost px-4 py-2" @click="loadPairing">
        <AppIcon name="refresh" :size="16" :stroke-width="2.2" />
        重新获取
      </button>
    </div>

    <div v-else class="flex flex-col items-center gap-5">
      <div class="rounded-3xl border-2 border-cream-400 bg-white p-3 shadow-card">
        <img :src="qrDataUrl" alt="平板配对二维码" class="h-56 w-56 sm:h-64 sm:w-64" />
      </div>

      <div class="w-full space-y-2">
        <label class="text-xs font-bold text-ink-muted" for="pairing-link">完整配对链接</label>
        <div class="flex flex-col gap-2 sm:flex-row">
          <input id="pairing-link" :value="pairingUrl" class="field flex-1 font-mono text-xs" readonly />
          <button
            type="button"
            class="btn px-4 py-2.5"
            :class="copied ? 'btn-success' : 'btn-sky'"
            @click="copyLink"
          >
            <AppIcon :name="copied ? 'check' : 'copy'" :size="16" :stroke-width="2.4" />
            {{ copied ? '已复制' : '复制链接' }}
          </button>
        </div>
      </div>

      <div class="w-full rounded-2xl border-2 border-cream-300 bg-cream-100 px-3.5 py-3 text-xs font-medium text-ink-muted">
        <p class="font-bold text-ink-soft">配对口令</p>
        <p class="mt-1 break-all font-mono text-[11px] text-ink-muted">{{ token }}</p>
        <p class="mt-2 leading-5">
          在平板浏览器地址栏输入上述链接后，平板会自动记住 365 天配对状态；请勿把该链接发给他人。
        </p>
      </div>
    </div>

    <template #footer>
      <div class="flex justify-end">
        <button type="button" class="btn btn-primary px-5 py-2.5" @click="emit('close')">完成</button>
      </div>
    </template>
  </BaseModal>
</template>
