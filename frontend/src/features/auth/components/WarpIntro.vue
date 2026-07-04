<script setup lang="ts">
// features/auth/components/WarpIntro.vue —— 光速穿越开场 + 熔金冷调登录外壳
// 取代旧 CinematicIntro：
//  - 全屏 canvas 星场「光速穿越」(~2.2s) → 白闪 → 急减速定格
//  - 切入登录场景：熔金流场底纹 + 玻璃面板（由默认 slot 填充表单）
//  - 青蓝衬底 × 橙金点睛；prefers-reduced-motion / 本会话已看过 时跳过开场
// 契约（与调用方约定）：
//  props: variant / tag(面板上方副标题) / introTitle(开场结尾大字，默认品牌名)
//  emit: ready（交互就绪，调用方据此聚焦输入框）
//  slot: 默认插槽 = 玻璃面板内容（表单）

import { ref, onMounted, onBeforeUnmount } from 'vue'
import SkinToggle from '@/components/SkinToggle.vue'
import '../warp.css'

const ICON_URL = '/static/img/icon.png'

type Variant = 'login' | 'password'

// 模块级标记：同一 SPA 会话只完整放一次开场（/login ↔ /password 内跳过，整页刷新重放）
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

const warpRef = ref<HTMLCanvasElement | null>(null)
const fieldRef = ref<HTMLCanvasElement | null>(null)
const legendShow = ref(false)
const flashGo = ref(false)
const introHidden = ref(skipIntro)
const sceneIn = ref(skipIntro)

const DUR = 2200
let done = false
let warpRaf = 0
let fieldRaf = 0
const fieldCleanups: Array<() => void> = []

// ===================== 开场：光速穿越 =====================
function runWarp(): void {
  const cv = warpRef.value
  if (!cv) return
  const wx = cv.getContext('2d')
  if (!wx) return
  let CX = 0
  let CY = 0
  const stars: Array<{ x: number; y: number; z: number; pz: number; hue: number }> = []

  const resetStar = (s: (typeof stars)[number], init = false): typeof s => {
    s.x = (Math.random() * 2 - 1) * innerWidth
    s.y = (Math.random() * 2 - 1) * innerHeight
    s.z = init ? Math.random() * innerWidth : innerWidth
    s.pz = s.z
    // 多数冷色青蓝(184~212)，约 1/8 橙金近景点缀(20~42)
    s.hue = Math.random() < 0.12 ? 20 + Math.random() * 22 : 184 + Math.random() * 28
    return s
  }
  const sizeCanvas = (): void => {
    const d = Math.min(devicePixelRatio || 1, 2)
    cv.width = innerWidth * d
    cv.height = innerHeight * d
    cv.style.width = innerWidth + 'px'
    cv.style.height = innerHeight + 'px'
    wx.setTransform(d, 0, 0, d, 0, 0)
    CX = innerWidth / 2
    CY = innerHeight / 2
  }
  sizeCanvas()
  window.addEventListener('resize', sizeCanvas)

  for (let i = 0; i < 560; i++) stars.push(resetStar({ x: 0, y: 0, z: 0, pz: 0, hue: 0 }, true))

  // 速度曲线：起步 → 冲刺 → 急减速定格
  const speedAt = (p: number): number => {
    if (p < 0.18) return 0.6 + p * 2
    if (p < 0.78) return 1.0 + (p - 0.18) * 9
    return Math.max(0.3, 6.0 - (p - 0.78) * 26)
  }

  let t0: number | null = null
  const frame = (ts: number): void => {
    if (t0 === null) t0 = ts
    const p = Math.min((ts - t0) / DUR, 1)
    wx.globalCompositeOperation = 'source-over'
    wx.fillStyle = `rgba(4,7,13,${0.3 + p * 0.15})`
    wx.fillRect(0, 0, innerWidth, innerHeight)
    wx.globalCompositeOperation = 'lighter'
    const spd = speedAt(p) * 16
    for (const s of stars) {
      s.pz = s.z
      s.z -= spd
      if (s.z < 1) {
        resetStar(s)
        s.pz = s.z = innerWidth
        continue
      }
      const sx = CX + (s.x / s.z) * innerWidth
      const sy = CY + (s.y / s.z) * innerWidth
      const px = CX + (s.x / s.pz) * innerWidth
      const py = CY + (s.y / s.pz) * innerWidth
      const k = 1 - s.z / innerWidth
      wx.strokeStyle = `hsla(${s.hue},98%,${45 + k * 45}%,${0.25 + k * 0.7})`
      wx.lineWidth = Math.max(0.4, k * 2.6)
      wx.lineCap = 'round'
      wx.beginPath()
      wx.moveTo(px, py)
      wx.lineTo(sx, sy)
      wx.stroke()
    }
    // 中心光核（冷青白为主，极小暖核点睛）
    const g = wx.createRadialGradient(CX, CY, 0, CX, CY, 220 * (0.4 + p))
    g.addColorStop(0, `rgba(255,210,150,${0.05 + p * 0.12})`)
    g.addColorStop(0.18, `rgba(150,225,255,${0.05 + p * 0.18})`)
    g.addColorStop(1, 'rgba(90,170,255,0)')
    wx.fillStyle = g
    wx.fillRect(0, 0, innerWidth, innerHeight)
    legendShow.value = p > 0.3 && p < 0.82
    if (p >= 1) {
      window.removeEventListener('resize', sizeCanvas)
      finish()
      return
    }
    warpRaf = requestAnimationFrame(frame)
  }
  fieldCleanups.push(() => window.removeEventListener('resize', sizeCanvas))
  warpRaf = requestAnimationFrame(frame)
}

function finish(): void {
  if (done) return
  done = true
  cancelAnimationFrame(warpRaf)
  flashGo.value = true
  legendShow.value = false
  window.setTimeout(() => {
    introHidden.value = true
    sceneIn.value = true
    startField()
    markSeenAndReady(120)
  }, 180)
}

function skip(): void {
  if (done) return
  finish()
}

function markSeenAndReady(delay: number): void {
  introSeenInSpaSession = true
  window.setTimeout(() => emit('ready'), delay)
}

// ===================== 登录场景：熔金流场 =====================
function startField(): void {
  const cv = fieldRef.value
  if (!cv) return
  const ctx = cv.getContext('2d')
  if (!ctx) return
  let W = 0
  let H = 0
  let DPR = 1
  let t = 0
  let ps: Array<{
    x: number
    y: number
    vx: number
    vy: number
    life: number
    sp: number
    hue: number
  }> = []
  const m = { x: -9999, y: -9999, a: false }

  const init = (): void => {
    const N = Math.round((innerWidth * innerHeight) / 7200)
    ps = []
    for (let i = 0; i < N; i++)
      ps.push({
        x: Math.random() * W,
        y: Math.random() * H,
        vx: 0,
        vy: 0,
        life: Math.random() * 240,
        sp: 0.45 + Math.random(),
        hue: Math.random() < 0.22 ? 20 + Math.random() * 24 : 184 + Math.random() * 28,
      })
  }
  const sizeCanvas = (): void => {
    DPR = Math.min(devicePixelRatio || 1, 2)
    W = cv.width = innerWidth * DPR
    H = cv.height = innerHeight * DPR
    cv.style.width = innerWidth + 'px'
    cv.style.height = innerHeight + 'px'
    init()
  }
  const nz = (x: number, y: number): number =>
    (Math.sin(x * 0.0015 + t * 0.0006) * Math.cos(y * 0.0013 - t * 0.0005) +
      Math.sin((x + y) * 0.001 - t * 0.0007)) *
    Math.PI *
    1.1
  const step = (): void => {
    t++
    ctx.fillStyle = 'rgba(4,7,13,0.078)'
    ctx.fillRect(0, 0, W, H)
    ctx.globalCompositeOperation = 'lighter'
    const cx = W * 0.5
    const cy = H * 0.46
    for (const p of ps) {
      const a = nz(p.x, p.y)
      let ax = Math.cos(a)
      let ay = Math.sin(a)
      ax += (cx - p.x) * 0.00006
      ay += (cy - p.y) * 0.00006
      if (m.a) {
        const dx = m.x * DPR - p.x
        const dy = m.y * DPR - p.y
        const d2 = dx * dx + dy * dy
        if (d2 < 46000 * DPR * DPR) {
          const d = Math.sqrt(d2) + 0.01
          ax += (dx / d) * 1.6
          ay += (dy / d) * 1.6
          p.life = Math.min(p.life, 40)
        }
      }
      p.vx = (p.vx + ax * 0.22) * 0.87
      p.vy = (p.vy + ay * 0.22) * 0.87
      const px = p.x
      const py = p.y
      p.x += p.vx * p.sp * 2.3
      p.y += p.vy * p.sp * 2.3
      const sp = Math.min(Math.hypot(p.vx, p.vy), 3.2)
      ctx.strokeStyle = `hsla(${p.hue},96%,${30 + sp * 20}%,${0.32 + sp * 0.12})`
      ctx.lineWidth = DPR * (0.5 + sp * 0.55)
      ctx.lineCap = 'round'
      ctx.beginPath()
      ctx.moveTo(px, py)
      ctx.lineTo(p.x, p.y)
      ctx.stroke()
      p.life--
      if (p.life < 0 || p.x < 0 || p.x > W || p.y < 0 || p.y > H) {
        p.x = Math.random() * W
        p.y = Math.random() * H
        p.vx = p.vy = 0
        p.life = 140 + Math.random() * 180
      }
    }
    ctx.globalCompositeOperation = 'source-over'
    fieldRaf = requestAnimationFrame(step)
  }
  const onMove = (e: MouseEvent): void => {
    m.x = e.clientX
    m.y = e.clientY
    m.a = true
  }
  const onLeave = (): void => {
    m.a = false
  }
  window.addEventListener('resize', sizeCanvas)
  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseleave', onLeave)
  fieldCleanups.push(() => {
    window.removeEventListener('resize', sizeCanvas)
    window.removeEventListener('mousemove', onMove)
    window.removeEventListener('mouseleave', onLeave)
  })
  sizeCanvas()
  step()
}

function onKeydown(e: KeyboardEvent): void {
  if ((e.key === 'Escape' || e.key === ' ' || e.key === 'Enter') && !done) {
    // 仅在开场未结束时拦截，避免干扰表单内回车提交
    if (document.activeElement instanceof HTMLInputElement) return
    skip()
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  if (skipIntro) {
    done = true
    sceneIn.value = true
    introHidden.value = true
    // 等 DOM 就绪后再起流场
    window.requestAnimationFrame(() => startField())
    markSeenAndReady(60)
    return
  }
  window.requestAnimationFrame(() => runWarp())
})

onBeforeUnmount(() => {
  cancelAnimationFrame(warpRaf)
  cancelAnimationFrame(fieldRaf)
  window.removeEventListener('keydown', onKeydown)
  fieldCleanups.forEach((fn) => fn())
})
</script>

<template>
  <div class="warp-auth" :data-variant="variant" role="presentation">
    <!-- 开场 -->
    <canvas
      v-if="!introHidden"
      ref="warpRef"
      class="warp-canvas"
      aria-hidden="true"
      @click="skip"
    />
    <div v-if="!introHidden" class="legend" :class="{ show: legendShow }" aria-hidden="true">
      <div class="legend-inner">
        <img class="legend-icon" :src="ICON_URL" alt="SubNotifyHub" />
        <div class="wm">SUBNOTIFYHUB</div>
      </div>
    </div>
    <div v-if="!introHidden" class="flash" :class="{ go: flashGo }" aria-hidden="true" />
    <button v-if="!introHidden && !skipIntro" type="button" class="skip" @click="skip">
      跳过开场 ▸
    </button>

    <!-- 登录/重置场景 -->
    <div class="scene" :class="{ in: sceneIn, instant: skipIntro }">
      <canvas ref="fieldRef" class="field-canvas" aria-hidden="true" />
      <div class="amb" aria-hidden="true" />
      <div class="vig" aria-hidden="true" />
      <div class="grain" aria-hidden="true" />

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
            <span class="badge-ring" aria-hidden="true"></span>
            <span class="badge-ring r2" aria-hidden="true"></span>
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
