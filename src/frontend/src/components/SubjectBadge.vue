<script setup lang="ts">
/**
 * 彩色卡通科目贴纸徽章。
 *
 * 配色取 docs/facts/ui-design.md 的马卡龙科目色板，图标为内联彩色 SVG，
 * 供家长端作业卡片、PG-04 科目选择与后续 M2 孩子端共用。
 */
import { computed } from 'vue'

import { subjectTheme } from '../utils/format'

const props = withDefaults(
  defineProps<{
    subject: string
    size?: 'sm' | 'md'
    /** 仅图标不显示文字（紧凑场景） */
    iconOnly?: boolean
  }>(),
  { size: 'sm', iconOnly: false },
)

const theme = computed(() => subjectTheme(props.subject))
const iconSize = computed(() => (props.size === 'md' ? 18 : 14))
const chipClass = computed(() =>
  props.size === 'md'
    ? 'inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-bold ring-1 ring-inset'
    : 'inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold ring-1 ring-inset',
)
</script>

<template>
  <span :class="[chipClass, theme.bg, theme.text, theme.ring]">
    <svg
      :width="iconSize"
      :height="iconSize"
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      focusable="false"
      class="shrink-0"
    >
      <!-- 语文：珊瑚红翻开小书本 -->
      <g v-if="theme.key === 'chinese'">
        <path d="M2 3.9c0-.6.5-1.1 1.1-1.1H7.6v10H3.1C2.5 12.8 2 12.3 2 11.7V3.9Z" fill="currentColor" opacity="0.95" />
        <path d="M8.4 2.8h4.5c.6 0 1.1.5 1.1 1.1v7.8c0 .6-.5 1.1-1.1 1.1H8.4V2.8Z" fill="currentColor" opacity="0.6" />
        <path d="M3.6 5.2h2.4M3.6 7.2h2.4M9.9 5.2h2.4M9.9 7.2h2.4" stroke="#FFFFFF" stroke-width="0.9" stroke-linecap="round" opacity="0.85" />
      </g>

      <!-- 数学：天空蓝星星 + 积木数字 -->
      <g v-else-if="theme.key === 'math'">
        <path d="M8 1.6l1.7 3.6 3.9.5-2.9 2.6.8 3.9L8 10.3l-3.5 1.9.8-3.9L2.4 5.7l3.9-.5L8 1.6Z" fill="currentColor" />
        <circle cx="12.6" cy="12" r="2" fill="currentColor" opacity="0.45" />
        <circle cx="3.4" cy="12" r="1.6" fill="currentColor" opacity="0.3" />
      </g>

      <!-- 英语：柠檬黄 ABC 气球 -->
      <g v-else-if="theme.key === 'english'">
        <ellipse cx="7.8" cy="6.2" rx="4.3" ry="4.8" fill="currentColor" opacity="0.92" />
        <path d="M7.8 11v3.2" stroke="currentColor" stroke-width="1" stroke-linecap="round" opacity="0.7" />
        <text x="7.8" y="8.3" font-size="5.6" font-weight="700" text-anchor="middle" fill="#FFFFFF" font-family="sans-serif">A</text>
        <circle cx="12.6" cy="12.2" r="2.2" fill="currentColor" opacity="0.4" />
      </g>

      <!-- 体育：薄荷绿弹跳小球 -->
      <g v-else-if="theme.key === 'sport'">
        <circle cx="8" cy="8" r="6" fill="currentColor" opacity="0.9" />
        <path d="M2 8h12M8 2c2.4 2 2.4 10 0 12M8 2c-2.4 2-2.4 10 0 12" stroke="#FFFFFF" stroke-width="0.9" opacity="0.85" />
      </g>

      <!-- 美术：葡萄紫调色盘 -->
      <g v-else-if="theme.key === 'art'">
        <path d="M8 1.8a6.2 6.2 0 1 0 0 12.4c1 0 1.3-.7 1.3-1.4 0-1.4 1-1.9 2.2-1.9h.6c1.2 0 2-.8 2-2A6.4 6.4 0 0 0 8 1.8Z" fill="currentColor" />
        <circle cx="5.2" cy="5.6" r="1.1" fill="#FFFFFF" opacity="0.9" />
        <circle cx="9.4" cy="4.6" r="1.1" fill="#FFFFFF" opacity="0.7" />
        <circle cx="4.6" cy="9.4" r="1.1" fill="#FFFFFF" opacity="0.7" />
      </g>

      <!-- 科学：湖蓝放大镜 / 烧瓶 -->
      <g v-else-if="theme.key === 'science'">
        <path d="M6.6 2h4.8v3.2l3 6.4c.5 1.1-.2 2.4-1.5 2.4H3.1c-1.3 0-2-1.3-1.5-2.4l3-6.4V2Z" fill="currentColor" opacity="0.55" />
        <path d="M5.6 1.6h6.8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
        <circle cx="11.8" cy="12.4" r="1" fill="currentColor" opacity="0.9" />
        <circle cx="9" cy="9.6" r="0.8" fill="#FFFFFF" opacity="0.85" />
      </g>

      <!-- 音乐 / 其他：蜜桃橙音符 -->
      <g v-else-if="theme.key === 'music'">
        <ellipse cx="5.4" cy="12.2" rx="2.2" ry="1.8" transform="rotate(-18 5.4 12.2)" fill="currentColor" />
        <path d="M7.4 11.6V3.4l5.2-1.2v7.8" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" />
        <ellipse cx="11.4" cy="10.4" rx="2" ry="1.7" transform="rotate(-18 11.4 10.4)" fill="currentColor" opacity="0.8" />
      </g>

      <!-- 其他：小星星徽章 -->
      <g v-else>
        <path d="M8 1.4l1.9 4 4.4.6-3.2 2.9.9 4.4L8 11.2l-4 2.1.9-4.4L1.7 6l4.4-.6L8 1.4Z" fill="currentColor" />
      </g>
    </svg>
    <span v-if="!iconOnly">{{ subject }}</span>
  </span>
</template>
