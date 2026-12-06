<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'

import AppIcon from './AppIcon.vue'

const props = withDefaults(
  defineProps<{
    title: string
    subtitle?: string
    size?: 'md' | 'lg'
    closeOnBackdrop?: boolean
  }>(),
  { subtitle: '', size: 'md', closeOnBackdrop: true },
)

const emit = defineEmits<{ close: [] }>()

const panelClass = computed(() => (props.size === 'lg' ? 'sm:max-w-2xl' : 'sm:max-w-lg'))

function onBackdrop(): void {
  if (props.closeOnBackdrop) emit('close')
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') emit('close')
}

const previousOverflow = document.body.style.overflow

onMounted(() => {
  document.body.style.overflow = 'hidden'
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  document.body.style.overflow = previousOverflow
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="modal" appear>
      <div class="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-6">
        <div class="absolute inset-0 bg-[#5B4636]/40 backdrop-blur-[2px]" @click="onBackdrop" />
        <div
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          class="relative flex max-h-[92vh] w-full flex-col overflow-hidden rounded-t-3xl border-2 border-cream-400 bg-cream-50 shadow-lift sm:max-h-[88vh] sm:rounded-4xl"
          :class="panelClass"
        >
          <header class="flex items-start justify-between gap-3 border-b-2 border-cream-300 bg-cream-100 px-5 py-4">
            <div class="min-w-0">
              <h2 class="text-base font-extrabold text-ink">{{ title }}</h2>
              <p v-if="subtitle" class="mt-0.5 text-xs leading-5 text-ink-muted">{{ subtitle }}</p>
            </div>
            <button
              type="button"
              class="btn btn-ghost h-10 w-10 shrink-0 rounded-full"
              aria-label="关闭弹层"
              @click="emit('close')"
            >
              <AppIcon name="close" :size="18" :stroke-width="2.2" />
            </button>
          </header>

          <div class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
            <slot />
          </div>

          <footer v-if="$slots.footer" class="safe-bottom border-t-2 border-cream-300 bg-cream-100 px-5 py-3">
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal-enter-active,
.modal-leave-active {
  transition: opacity 0.18s ease;
}

.modal-enter-active > div:last-child,
.modal-leave-active > div:last-child {
  transition: transform 0.2s ease, opacity 0.2s ease;
}

.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}

.modal-enter-from > div:last-child,
.modal-leave-to > div:last-child {
  transform: translateY(16px) scale(0.98);
}
</style>
