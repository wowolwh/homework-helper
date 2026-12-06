<script setup lang="ts">
/** /kid 占位页（M2 上线孩子端前的友好提示，避免访问时白屏 404）。 */
import { computed } from 'vue'
import { useRoute } from 'vue-router'

import AppIcon from '../components/AppIcon.vue'

const route = useRoute()
const hasPairingToken = computed(() => typeof route.query.token === 'string' && route.query.token.length > 0)
</script>

<template>
  <div class="flex min-h-screen items-center justify-center px-4 py-10">
    <div class="w-full max-w-md rounded-3xl bg-white p-8 text-center shadow-lift ring-1 ring-slate-200/60">
      <div class="mx-auto flex h-20 w-20 items-center justify-center rounded-3xl bg-brand-50 text-brand-500">
        <AppIcon name="spark" :size="36" />
      </div>

      <h1 class="mt-5 text-xl font-semibold text-slate-900">孩子端正在准备中</h1>
      <p class="mt-2 text-sm leading-6 text-slate-500">
        孩子端将于 M2 上线，到时候这块平板上会显示今天的作业卡片、语音提问和小喇叭点读。
      </p>

      <div
        v-if="hasPairingToken"
        class="mt-5 flex items-start gap-2 rounded-xl bg-emerald-50 px-3.5 py-3 text-left text-xs leading-5 text-emerald-800"
      >
        <AppIcon name="check" :size="16" class="mt-0.5 shrink-0" />
        <span>已识别家长分享的配对链接，孩子端上线后会自动完成配对，无需再次操作。</span>
      </div>

      <p class="mt-6 text-xs leading-5 text-slate-400">
        本页面为孩子端专属入口，不提供任何家长管理功能。
      </p>
    </div>
  </div>
</template>
