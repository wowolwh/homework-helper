<script setup lang="ts">
/** /kid 占位页（M2 上线孩子端前的友好提示，避免访问时白屏 404）。 */
import { computed } from 'vue'
import { useRoute } from 'vue-router'

import AppIcon from '../components/AppIcon.vue'
import MascotStar from '../components/MascotStar.vue'

const route = useRoute()
const hasPairingToken = computed(() => typeof route.query.token === 'string' && route.query.token.length > 0)
</script>

<template>
  <div class="flex min-h-screen items-center justify-center px-4 py-10">
    <div
      class="relative w-full max-w-md overflow-hidden rounded-4xl border-2 border-cream-400 bg-cream-50 p-8 text-center shadow-lift"
    >
      <!-- 云朵糖果装饰 -->
      <span class="pointer-events-none absolute -left-6 -top-4 h-20 w-24 rounded-full bg-[#E6F4FF]" />
      <span class="pointer-events-none absolute -right-8 top-8 h-16 w-20 rounded-full bg-[#FFEBD6]" />
      <span class="pointer-events-none absolute left-10 top-24 h-2.5 w-2.5 rounded-full bg-[#FFD84D]" />
      <span class="pointer-events-none absolute right-12 top-32 h-2 w-2 rounded-full bg-planet-300" />

      <div class="relative mx-auto flex justify-center">
        <MascotStar mood="cheer" :size="156" />
      </div>

      <h1 class="mt-4 text-xl font-extrabold text-ink">孩子端正在准备中</h1>
      <p class="mt-2 text-sm font-medium leading-6 text-ink-muted">
        孩子端将于 M2 上线，到时候这块平板上会显示今天的作业卡片、语音提问和小喇叭点读。
      </p>

      <div
        v-if="hasPairingToken"
        class="mt-5 flex items-start gap-2 rounded-2xl border-2 border-mint-500/40 bg-mint-50 px-3.5 py-3 text-left text-xs font-medium leading-5 text-[#1B7C36]"
      >
        <AppIcon name="check" :size="16" :stroke-width="2.4" class="mt-0.5 shrink-0" />
        <span>已识别家长分享的配对链接，孩子端上线后会自动完成配对，无需再次操作。</span>
      </div>

      <p class="mt-6 text-xs font-medium leading-5 text-ink-faint">
        本页面为孩子端专属入口，不提供任何家长管理功能。
      </p>
    </div>
  </div>
</template>
