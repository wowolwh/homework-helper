<script setup lang="ts">
/**
 * 原创卡通小星球「小星仔 Starry」——纯内联 SVG，不依赖任何外部图片。
 *
 * 形象：圆滚滚的奶油黄/阳光橙小星球 + 一圈天蓝行星环 + 头顶发光小星星天线
 *      + 豆豆笑眼与粉红腮红。
 * 表情：happy 开心欢迎 / thinking 解析思考 / cheer 庆祝撒花 / sleepy 空状态休息。
 * 供家长端（PG-03/PG-04/登录页）与后续孩子平板端共用。
 */
import { computed, useId } from 'vue'

const props = withDefaults(
  defineProps<{
    mood?: 'happy' | 'thinking' | 'cheer' | 'sleepy'
    size?: number | string
    /** 关闭漂浮/闪烁动效（静态截屏或打印场景） */
    still?: boolean
  }>(),
  { mood: 'happy', size: 96, still: false },
)

const uid = useId()
const bodyId = computed(() => `starry-body-${uid}`)
const ringId = computed(() => `starry-ring-${uid}`)
const glowId = computed(() => `starry-glow-${uid}`)

const moodLabel = computed(
  () =>
    ({
      happy: '小星仔正在开心打招呼',
      thinking: '小星仔正在思考',
      cheer: '小星仔在庆祝',
      sleepy: '小星仔在打盹',
    })[props.mood],
)
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 120 120"
    fill="none"
    role="img"
    :aria-label="moodLabel"
    :class="still ? '' : 'starry'"
  >
    <defs>
      <radialGradient :id="bodyId" cx="36%" cy="26%" r="80%">
        <stop offset="0%" stop-color="#FFF7DA" />
        <stop offset="40%" stop-color="#FFE39E" />
        <stop offset="76%" stop-color="#FFAE59" />
        <stop offset="100%" stop-color="#FF8A2B" />
      </radialGradient>
      <linearGradient :id="ringId" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="#9AD3FF" />
        <stop offset="55%" stop-color="#38A1FF" />
        <stop offset="100%" stop-color="#1C7ED6" />
      </linearGradient>
      <radialGradient :id="glowId" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#FFE08A" stop-opacity="0.8" />
        <stop offset="100%" stop-color="#FFE08A" stop-opacity="0" />
      </radialGradient>
    </defs>

    <!-- 头顶星星天线的柔光 -->
    <circle cx="60" cy="16" r="15" :fill="`url(#${glowId})`" />

    <!-- 天线 -->
    <path d="M60 30V22" stroke="#FFB877" stroke-width="3.2" stroke-linecap="round" />

    <!-- 行星环（后半段，被星球本体遮挡） -->
    <g transform="rotate(-16 60 80)">
      <ellipse cx="60" cy="80" rx="54" ry="16" :stroke="`url(#${ringId})`" stroke-width="7" opacity="0.8" />
    </g>

    <!-- 星球本体 -->
    <circle cx="60" cy="64" r="36" :fill="`url(#${bodyId})`" stroke="#F09248" stroke-width="2.2" />

    <!-- 星球表面的小陨石坑 -->
    <ellipse cx="76" cy="46" rx="4.2" ry="3.2" fill="#FFCF95" opacity="0.5" />
    <ellipse cx="44" cy="44" rx="3" ry="2.3" fill="#FFCF95" opacity="0.4" />

    <!-- 行星环（前半段，压在星球下缘上） -->
    <g transform="rotate(-16 60 80)">
      <path
        d="M6 80a54 16 0 0 0 108 0"
        :stroke="`url(#${ringId})`"
        stroke-width="7"
        stroke-linecap="round"
        opacity="0.95"
      />
    </g>

    <!-- 头顶小星星 -->
    <g :class="still ? '' : 'starry-twinkle'">
      <path
        d="M60 4.5l2.9 6.4 7 0.7-5.2 4.7 1.5 6.9-6.2-3.6-6.2 3.6 1.5-6.9-5.2-4.7 7-0.7 2.9-6.4Z"
        fill="#FFD84D"
        stroke="#F2B01E"
        stroke-width="1.6"
        stroke-linejoin="round"
      />
    </g>

    <!-- 腮红 -->
    <ellipse cx="37" cy="66" rx="7.2" ry="4.3" fill="#FF9EB0" opacity="0.5" />
    <ellipse cx="83" cy="66" rx="7.2" ry="4.3" fill="#FF9EB0" opacity="0.5" />

    <!-- 表情：happy -->
    <g v-if="mood === 'happy'">
      <ellipse cx="48" cy="56" rx="4.5" ry="5.3" fill="#4A3628" />
      <ellipse cx="72" cy="56" rx="4.5" ry="5.3" fill="#4A3628" />
      <circle cx="46.4" cy="54" r="1.55" fill="#FFFFFF" opacity="0.92" />
      <circle cx="70.4" cy="54" r="1.55" fill="#FFFFFF" opacity="0.92" />
      <path d="M50 66c4 6 16 6 20 0" stroke="#4A3628" stroke-width="3.2" stroke-linecap="round" />
    </g>

    <!-- 表情：thinking -->
    <g v-else-if="mood === 'thinking'">
      <ellipse cx="48" cy="54" rx="4.3" ry="5.1" fill="#4A3628" />
      <ellipse cx="49.4" cy="52" rx="1.5" ry="1.7" fill="#FFFFFF" opacity="0.92" />
      <path d="M65 54q7-4 13 0" stroke="#4A3628" stroke-width="3.2" stroke-linecap="round" />
      <ellipse cx="60" cy="68" rx="4.4" ry="3.8" fill="#4A3628" />
      <g class="starry-bubble">
        <circle cx="95" cy="38" r="4" fill="#FFFFFF" stroke="#B6DFFF" stroke-width="2" />
        <circle cx="104" cy="26" r="6" fill="#FFFFFF" stroke="#B6DFFF" stroke-width="2" />
        <text x="101.2" y="30.4" font-size="8" font-weight="700" fill="#1C7ED6" font-family="sans-serif">?</text>
      </g>
    </g>

    <!-- 表情：cheer -->
    <g v-else-if="mood === 'cheer'">
      <path d="M42 57q6-7 12 0" stroke="#4A3628" stroke-width="3.4" stroke-linecap="round" />
      <path d="M66 57q6-7 12 0" stroke="#4A3628" stroke-width="3.4" stroke-linecap="round" />
      <path d="M49 64q11 14 22 0q-11 5-22 0Z" fill="#4A3628" />
      <path d="M55 72q5 4 10 0" fill="#FF9EB0" opacity="0.85" />
      <g class="starry-confetti">
        <circle cx="20" cy="38" r="3" fill="#FF8A2B" />
        <circle cx="100" cy="48" r="2.6" fill="#38A1FF" />
        <circle cx="26" cy="72" r="2.4" fill="#34C759" />
        <circle cx="94" cy="82" r="3" fill="#FF5C72" />
        <path d="M14 54l1.6 3.4 3.4 1.6-3.4 1.6L14 64l-1.6-3.4L9 59l3.4-1.6L14 54Z" fill="#FFD84D" />
        <path d="M106 32l1.4 3 3 1.4-3 1.4-1.4 3-1.4-3-3-1.4 3-1.4 1.4-3Z" fill="#FFD84D" />
      </g>
    </g>

    <!-- 表情：sleepy -->
    <g v-else>
      <path d="M42 57q6 6 12 0" stroke="#4A3628" stroke-width="3.2" stroke-linecap="round" />
      <path d="M66 57q6 6 12 0" stroke="#4A3628" stroke-width="3.2" stroke-linecap="round" />
      <ellipse cx="60" cy="68" rx="3.6" ry="3" fill="#4A3628" />
      <g class="starry-zzz" fill="#8ACBFF">
        <text x="92" y="32" font-size="11" font-weight="700" font-family="sans-serif">z</text>
        <text x="101" y="22" font-size="8" font-weight="700" font-family="sans-serif">z</text>
      </g>
    </g>
  </svg>
</template>

<style scoped>
.starry {
  animation: starry-float 4.5s ease-in-out infinite;
  transform-origin: 50% 60%;
}

.starry-twinkle {
  animation: starry-twinkle 2.6s ease-in-out infinite;
  transform-origin: 60px 12px;
}

.starry-bubble,
.starry-confetti,
.starry-zzz {
  animation: starry-pop 3.2s ease-in-out infinite;
}

@keyframes starry-float {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-4%);
  }
}

@keyframes starry-twinkle {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.78;
    transform: scale(0.9) rotate(-6deg);
  }
}

@keyframes starry-pop {
  0%,
  100% {
    opacity: 0.75;
    transform: translateY(0);
  }
  50% {
    opacity: 1;
    transform: translateY(-3px);
  }
}

@media (prefers-reduced-motion: reduce) {
  .starry,
  .starry-twinkle,
  .starry-bubble,
  .starry-confetti,
  .starry-zzz {
    animation: none;
  }
}
</style>
