<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import { toasts, toast } from '../composables/useToast'

const toneClass: Record<string, string> = {
  success: 'border-mint-500/45 bg-mint-50 text-[#1B7C36]',
  error: 'border-berry-500/45 bg-berry-50 text-[#B22C40]',
  info: 'border-brand-300/70 bg-[#FFF6E4] text-[#8E3A0E]',
}

const toneIcon: Record<string, 'check' | 'alert' | 'sparkles'> = {
  success: 'check',
  error: 'alert',
  info: 'sparkles',
}
</script>

<template>
  <div class="pointer-events-none fixed inset-x-0 bottom-6 z-[70] flex flex-col items-center gap-2 px-4">
    <transition-group name="toast">
      <div
        v-for="item in toasts"
        :key="item.id"
        class="pointer-events-auto flex max-w-md items-start gap-2.5 rounded-2xl border-2 px-4 py-2.5 text-sm font-medium shadow-card"
        :class="toneClass[item.tone] ?? toneClass.info"
        role="status"
      >
        <AppIcon :name="toneIcon[item.tone] ?? 'sparkles'" :size="16" :stroke-width="2.2" class="mt-1 shrink-0" />
        <span class="leading-6">{{ item.message }}</span>
        <button
          type="button"
          class="ml-1 mt-1 rounded-full p-0.5 opacity-60 transition hover:opacity-100"
          aria-label="关闭提示"
          @click="toast.dismiss(item.id)"
        >
          <svg viewBox="0 0 24 24" class="h-4 w-4" fill="none" stroke="currentColor" stroke-width="2.4">
            <path d="M18 6 6 18M6 6l12 12" stroke-linecap="round" />
          </svg>
        </button>
      </div>
    </transition-group>
  </div>
</template>

<style scoped>
.toast-enter-active,
.toast-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(10px) scale(0.96);
}
</style>
