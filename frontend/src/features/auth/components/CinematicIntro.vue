<script setup lang="ts">
// features/auth/components/CinematicIntro.vue —— 影视感登录壳
// Netflix / Apple TV+ Hero Takeover 路线：
//  - 5 张海报快剪 + Ken Burns 推拉
//  - cinemascope letterbox 黑边
//  - 胶片噪点 + 内插快门白闪
//  - 电影字幕标题
//  - 落地后海报常驻模糊作为底纹
// 默认账号 admin/admin 提示由调用方放在 slot 里。

import { ref, onMounted, onBeforeUnmount, computed } from 'vue'
import { fetchDashboardHomePosters } from '../api'

type Variant = 'login' | 'password'
type Phase = 'intro' | 'titling' | 'settling' | 'settled'

// 模块级标记：同一个 SPA 会话只完整放一次开场
// 在 /login → /password 内跳时跳过开场，但整页刷新会重放
let introSeenInSpaSession = false

const props = withDefaults(
  defineProps<{
    variant?: Variant
    title?: string
    subtitle?: string
  }>(),
  { variant: 'login', title: 'SUBNOTIFYHUB', subtitle: 'A SUBSCRIPTION OVERTURE' },
)

const emit = defineEmits<{
  (e: 'ready'): void
}>()

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

const initiallySkipIntro = prefersReducedMotion() || introSeenInSpaSession

// 阶段状态
const phase = ref<Phase>(initiallySkipIntro ? 'settled' : 'intro')
const activePoster = ref(0)
const grainOn = ref(initiallySkipIntro)
const titling = ref(false)
const titleLeaving = ref(false)
const cardEntered = ref(initiallySkipIntro)
const shutterFlashing = ref(false)
const settled = ref(initiallySkipIntro)

// 海报数据
const posters = ref<string[]>([])
const FALLBACK_POSTERS = Array.from({ length: 8 }, () => '/static/img/poster_placeholder.svg')

// 角落 timecode（mono 字幕）
const timecode = ref('00:00:00:00')
let timecodeStart = 0
let timecodeRaf = 0

// 时间机
const timers: number[] = []
const setTimer = (fn: () => void, delay: number): void => {
  timers.push(window.setTimeout(fn, delay))
}
const clearTimers = (): void => {
  timers.forEach((id) => window.clearTimeout(id))
  timers.length = 0
}

// 减动画检测
const reduceMotion = computed(() => {
  return prefersReducedMotion()
})

// 是否跳过完整开场：减动画用户、或本会话已看过
const skipIntro = computed<boolean>(() => reduceMotion.value || introSeenInSpaSession)
function markIntroSeen(): void {
  introSeenInSpaSession = true
}

// 准备海报：fetch 失败时用 fallback；同时预加载，避免白闪
async function preparePosters(): Promise<void> {
  let urls: string[] = []
  try {
    urls = await fetchDashboardHomePosters()
  } catch {
    urls = []
  }
  // 真实海报至少 1 张就用，不足 5 张补占位符（保证开场快剪有素材）
  const real = urls.slice(0, 5)
  const padded = real.length === 0
    ? FALLBACK_POSTERS
    : [...real, ...FALLBACK_POSTERS].slice(0, 5)
  posters.value = padded
  // 预加载
  padded.forEach((src) => {
    const img = new Image()
    img.src = src
  })
}

// 开场剧本（毫秒时间线）
function startStoryboard(): void {
  if (skipIntro.value) {
    // 降级 / 已看过：直接落到 settled 态
    activePoster.value = Math.max(0, posters.value.length - 1)
    grainOn.value = true
    titling.value = false
    cardEntered.value = true
    settled.value = true
    phase.value = 'settled'
    markIntroSeen()
    setTimer(() => emit('ready'), 60)
    return
  }

  startTimecode()

  // 海报快剪：t=120 / 380 / 620 / 860 / 1100
  setTimer(() => { activePoster.value = 0 }, 120)
  setTimer(() => { activePoster.value = 1 }, 380)
  // 第 1→2 张之间内插快门白闪
  setTimer(() => { shutterFlashing.value = true }, 380)
  setTimer(() => { shutterFlashing.value = false }, 460)
  setTimer(() => { activePoster.value = 2 }, 620)
  setTimer(() => { activePoster.value = 3 }, 860)
  setTimer(() => { activePoster.value = 4 }, 1100)

  // 胶片颗粒 t=1300
  setTimer(() => { grainOn.value = true }, 1300)

  // 标题 t=1500
  setTimer(() => { phase.value = 'titling'; titling.value = true }, 1500)

  // 暗化 + 模糊背景 t=2400
  setTimer(() => { phase.value = 'settling'; settled.value = true }, 2400)

  // 标题撤场 t=2600
  setTimer(() => { titleLeaving.value = true }, 2600)

  // letterbox 收 + 卡片入场 t=2800
  setTimer(() => {
    phase.value = 'settled'
    cardEntered.value = true
  }, 2800)

  // 交互就绪 t=3300
  setTimer(() => {
    markIntroSeen()
    emit('ready')
  }, 3300)
}

// timecode 跑秒（仅在 letterbox 内的 mono 字幕用，settled 后停止以省 CPU）
function startTimecode(): void {
  timecodeStart = performance.now()
  const tick = (): void => {
    if (settled.value) return // 落地后停止刷新
    const elapsedMs = performance.now() - timecodeStart
    const totalSec = Math.floor(elapsedMs / 1000)
    const hh = String(Math.floor(totalSec / 3600)).padStart(2, '0')
    const mm = String(Math.floor((totalSec % 3600) / 60)).padStart(2, '0')
    const ss = String(totalSec % 60).padStart(2, '0')
    const ff = String(Math.floor(((elapsedMs % 1000) / 1000) * 24)).padStart(2, '0')
    timecode.value = `${hh}:${mm}:${ss}:${ff}`
    timecodeRaf = window.requestAnimationFrame(tick)
  }
  timecodeRaf = window.requestAnimationFrame(tick)
}

// 用户主动跳过开场（点击/Escape）
function skipToSettled(): void {
  if (settled.value) return
  clearTimers()
  if (timecodeRaf) {
    window.cancelAnimationFrame(timecodeRaf)
    timecodeRaf = 0
  }
  shutterFlashing.value = false
  titling.value = false
  titleLeaving.value = false
  activePoster.value = Math.max(0, posters.value.length - 1)
  grainOn.value = true
  cardEntered.value = true
  settled.value = true
  phase.value = 'settled'
  markIntroSeen()
  emit('ready')
}

function onStageKeydown(ev: KeyboardEvent): void {
  if (ev.key === 'Escape' && !settled.value) skipToSettled()
}

const stageClass = computed(() => ({
  'is-intro': phase.value === 'intro' || phase.value === 'titling',
  'is-titling': titling.value && !titleLeaving.value,
  'is-leaving-title': titleLeaving.value,
  'is-grain-on': grainOn.value,
  'is-settled': settled.value,
}))

const wordmark = computed(() => (props.variant === 'password' ? 'SECURE CHANNEL · 安全通道' : 'SNH · OVERTURE'))

onMounted(async () => {
  window.addEventListener('keydown', onStageKeydown)
  if (skipIntro.value) {
    startStoryboard()
    void preparePosters()
    return
  }
  await preparePosters()
  // 给浏览器一帧时间渲染海报层，避免开场第一帧闪烁
  window.requestAnimationFrame(() => startStoryboard())
})

onBeforeUnmount(() => {
  clearTimers()
  if (timecodeRaf) window.cancelAnimationFrame(timecodeRaf)
  window.removeEventListener('keydown', onStageKeydown)
})

defineExpose({ phase, settled })
</script>

<template>
  <div
    class="cm-stage"
    :class="stageClass"
    :data-variant="variant"
    role="presentation"
    @click="skipToSettled"
  >
    <!-- 海报层 -->
    <div class="cm-poster-layer" aria-hidden="true">
      <div
        v-for="(src, idx) in posters"
        :key="idx"
        class="cm-poster"
        :class="{
          'is-active': activePoster === idx && !settled,
          'is-settled': settled && idx === activePoster,
        }"
        :style="{ backgroundImage: `url('${src}')` }"
      />
    </div>

    <!-- 暗化遮罩 -->
    <div class="cm-overlay" aria-hidden="true" />
    <!-- 胶片噪点 -->
    <div class="cm-grain" aria-hidden="true" />
    <!-- 快门白闪 -->
    <div
      class="cm-shutter"
      :class="{ 'is-flashing': shutterFlashing }"
      aria-hidden="true"
    />

    <!-- letterbox 黑边 -->
    <div class="cm-letterbox is-top" aria-hidden="true" />
    <div class="cm-letterbox is-bottom" aria-hidden="true" />

    <!-- 角落 mono 字幕 -->
    <div class="cm-credits is-top-left" aria-hidden="true">{{ wordmark }}</div>
    <div class="cm-credits is-top-right" aria-hidden="true">TAKE 01</div>
    <div class="cm-credits is-bottom-left" aria-hidden="true">SNH · {{ timecode }}</div>
    <div class="cm-credits is-bottom-right" aria-hidden="true">CINEMASCOPE 2.39 : 1</div>

    <!-- 开场标题 -->
    <div class="cm-title" aria-hidden="true">
      <div>
        <h2 class="cm-title__text">{{ title }}</h2>
        <span class="cm-title__hairline" />
        <p class="cm-title__sub" v-if="subtitle">{{ subtitle }}</p>
      </div>
    </div>

    <!-- 居中卡槽 —— 始终渲染（屏幕阅读器/键盘可达），开场时不可见、不可点 -->
    <div
      class="cm-stage__center"
      :class="{ 'is-hidden-during-intro': !cardEntered }"
      :aria-hidden="!cardEntered || undefined"
      :inert="!cardEntered || undefined"
      @click.stop
    >
      <slot :ready="cardEntered" />
    </div>

    <!-- 跳过开场提示（intro 期间显示，键盘用户友好） -->
    <button
      v-if="!settled && !skipIntro"
      type="button"
      class="cm-skip-btn"
      @click.stop="skipToSettled"
    >
      跳过开场 · ESC
    </button>
  </div>
</template>

<style scoped>
.cm-title__sub {
  margin: 14px 0 0;
  font-family: var(--cm-mono);
  font-size: 11px;
  letter-spacing: 0.32em;
  color: rgba(255, 255, 255, 0.55);
  text-transform: uppercase;
}

.cm-stage__center.is-hidden-during-intro {
  opacity: 0;
  pointer-events: none;
}

.cm-skip-btn {
  position: absolute;
  bottom: max(28px, calc(var(--cm-letterbox-h) + 16px));
  right: 24px;
  z-index: 50;
  padding: 8px 14px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 999px;
  color: rgba(255, 255, 255, 0.7);
  font-family: var(--cm-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  cursor: pointer;
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  transition: background-color 160ms ease-out, color 160ms ease-out;
}
.cm-skip-btn:hover { background: rgba(255, 255, 255, 0.14); color: #fff; }
.cm-skip-btn:focus-visible { outline: 2px solid var(--accent, #6366f1); outline-offset: 3px; }
@media (max-width: 479px) {
  .cm-skip-btn { right: 16px; bottom: 24px; padding: 6px 10px; font-size: 10px; }
}
</style>
