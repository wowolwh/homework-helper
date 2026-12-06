<script setup lang="ts">
import { toasts, toast } from '../composables/useToast'

const toneClass: Record<string, string> = {
  success: 'bg-emerald-600 text-white',
  error: 'bg-rose-600 text-white',
  info: 'bg-slate-900 text-white',
}
</script>

<template>
  <div class="pointer-events-none fixed inset-x-0 bottom-6 z-[70] flex flex-col items-center gap-2 px-4">
    <transition-group name="toast">
      <div
        v-for="item in toasts"
        :key="item.id"
        class="pointer-events-auto flex max-w-md items-start gap-2 rounded-xl px-4 py-2.5 text-sm shadow-lift"
        :class="toneClass[item.tone] ?? toneClass.info"
        role="status"
      >
        <span class="leading-6">{{ item.message }}</span>
        <button
          type="button"
          class="ml-1 mt-0.5 rounded-md p-0.5 opacity-70 transition hover:opacity-100"
          aria-label="关闭提示"
          @click="toast.dismiss(item.id)"
        >
          <svg viewBox="0 0 24 24" class="h-4 w-4" fill="none" stroke="currentColor" stroke-width="2">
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
  transform: translateY(10px) scale(0.98);
}
</style>
