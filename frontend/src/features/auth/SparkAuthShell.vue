<script setup lang="ts">
// features/auth/SparkAuthShell.vue —— 火花皮肤登录/改密外壳(浅色)
// 与 WarpIntro 对齐契约:props variant/tag、emit ready、默认 slot = 表单卡片内容。
//  - 火花递归动画作开场底(mode=intro),首次填满 → 切入登录场景 → emit ready
//  - prefers-reduced-motion / 本会话已看过:跳过开场直接显示场景
//  - 浅色纸白底 + 玻璃卡片,命名空间 .spark-auth,独立于 warp.css

import { ref, onMounted, onBeforeUnmount } from 'vue'
import SparkField from './spark/SparkField.vue'
import SkinToggle from '@/components/SkinToggle.vue'
import './spark-auth.css'

const ICON_URL = '/static/img/icon.png'

// 开场时长:短而克制。火花从中心生长一小段即柔和过渡到登录场景,
// 之后火花转入常驻背景继续生长(不再死等填满,填满需 10s+ 体验生硬)。
const INTRO_MS = 2200

type Variant = 'login' | 'password'

// 模块级标记:同一 SPA 会话只完整放一次开场(/login ↔ /password 内跳过)
let introSeenInSpaSession = false

withDefaults(
  defineProps<{
    variant?: Variant
    tag?: string
  }>(),
  { variant: 'login', tag: '登录进入媒体订阅控制中心' },
)

const emit = defineEmits<{ (e: 'ready'): void }>()

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

const skipIntro = prefersReducedMotion() || introSeenInSpaSession
const sceneIn = ref(skipIntro)
let introTimer: number | undefined

function markSeenAndReady(delay: number): void {
  introSeenInSpaSession = true
  window.setTimeout(() => emit('ready'), delay)
}

// 收场:火花生长一段后,登录场景柔和渐入(已无开场水印,开场即纯火花生长)。
function finishIntro(): void {
  if (sceneIn.value) return
  sceneIn.value = true
  markSeenAndReady(680)
}

onMounted(() => {
  if (skipIntro) {
    sceneIn.value = true
    markSeenAndReady(60)
    return
  }
  introTimer = window.setTimeout(finishIntro, INTRO_MS)
})

onBeforeUnmount(() => {
  if (introTimer) window.clearTimeout(introTimer)
})
</script>

<template>
  <div class="spark-auth" :data-variant="variant" role="presentation">
    <!-- 火花动画:浅色底全屏铺底。桌面 align=left → 生长偏左半区,表单靠右(左右分栏);
         窄屏 resolveCenterX 自动回中,表单也回中(大小屏自适应) -->
    <SparkField mode="background" align="left" />

    <!-- 登录/改密场景 -->
    <div class="scene" :class="{ in: sceneIn, instant: skipIntro }">
      <div class="paper-veil" aria-hidden="true" />

      <div class="bar">
        <img class="mk-img" :src="ICON_URL" alt="SubNotifyHub" />
        <span class="wm">SUBNOTIFYHUB</span>
        <div class="live"><i></i>LIVE · 推送服务在线</div>
        <!-- ⑦ 皮肤切换并入 bar 流(非浮层),与首页顶栏入口图标语言一致(SkinIcon) -->
        <SkinToggle variant="bar" />
      </div>

      <div class="center">
        <div class="stack">
          <div class="hero-badge">
            <img class="badge-icon" :src="ICON_URL" alt="SubNotifyHub" />
          </div>
          <h1 class="title">你的<em>私人</em>影视库</h1>
          <p class="tag">{{ tag }}</p>
          <slot />
        </div>
      </div>
    </div>
  </div>
</template>
