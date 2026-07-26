<script setup lang="ts">
// GlobalBackground.vue —— 全局 marquee 海报墙背景，挂在 App.vue 根层，所有页面共享。
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { AbortError } from '@/api/errors'
import { useDashboardApi } from '@/features/dashboard/api'

// variant：hero = dashboard 主视觉（流动海报墙，弱遮罩）；
// dim = 内容页氛围背景（静止 + 模糊 + 强遮罩，退成底噪不抢内容）。
const props = withDefaults(defineProps<{ variant?: 'hero' | 'dim' }>(), { variant: 'hero' })

const dashboardApi = useDashboardApi()
const urls = ref<string[]>([])
const loaded = ref(false)
let retryTimer: number | undefined

const POSTER_CACHE_KEY = 'subnotifyhub:global-bg-posters:v1'
const POSTER_DISPLAY_TTL_MS = 24 * 60 * 60 * 1000
const POSTER_REFRESH_TTL_MS = 5 * 60 * 1000
const POSTER_ROTATE_STEP_MS = 60 * 60 * 1000

interface PosterCachePayload {
  savedAt: number
  urls: string[]
}

function normalizePosterUrls(raw: unknown): string[] {
  if (!Array.isArray(raw)) return []
  const seen = new Set<string>()
  const out: string[] = []
  for (const item of raw) {
    if (typeof item !== 'string') continue
    const url = item.trim()
    if (!url || seen.has(url)) continue
    seen.add(url)
    out.push(url)
  }
  return out
}

function getLocalStorage(): Storage | null {
  if (typeof window === 'undefined') return null
  try {
    return window.localStorage
  } catch {
    return null
  }
}

function readPosterCache(now = Date.now()): PosterCachePayload | null {
  const storage = getLocalStorage()
  if (!storage) return null
  try {
    const parsed = JSON.parse(storage.getItem(POSTER_CACHE_KEY) || 'null') as Partial<PosterCachePayload> | null
    if (!parsed || typeof parsed.savedAt !== 'number') return null
    const cachedUrls = normalizePosterUrls(parsed.urls)
    if (cachedUrls.length === 0) return null
    if (now - parsed.savedAt > POSTER_DISPLAY_TTL_MS) return null
    return { savedAt: parsed.savedAt, urls: cachedUrls }
  } catch {
    return null
  }
}

function writePosterCache(nextUrls: string[], now = Date.now()): void {
  const storage = getLocalStorage()
  if (!storage || nextUrls.length === 0) return
  try {
    storage.setItem(POSTER_CACHE_KEY, JSON.stringify({ savedAt: now, urls: nextUrls }))
  } catch {
    // localStorage 可能被禁用或写满，背景墙不应影响主页面。
  }
}

function rotatePosterUrls(nextUrls: string[], now = Date.now()): string[] {
  if (nextUrls.length <= 1) return nextUrls
  const offset = Math.floor(now / POSTER_ROTATE_STEP_MS) % nextUrls.length
  return [...nextUrls.slice(offset), ...nextUrls.slice(0, offset)]
}

async function loadPosters(attempt = 0): Promise<void> {
  const now = Date.now()
  const cached = readPosterCache(now)
  if (cached) {
    urls.value = rotatePosterUrls(cached.urls, now)
    loaded.value = true
    if (now - cached.savedAt <= POSTER_REFRESH_TTL_MS) return
  }
  try {
    const home = await dashboardApi.fetchHome()
    const nextUrls = normalizePosterUrls(home.data.poster_wall_urls)
    if (nextUrls.length > 0) {
      writePosterCache(nextUrls)
      urls.value = rotatePosterUrls(nextUrls)
    } else if (!cached) {
      urls.value = []
    }
    loaded.value = true
  } catch (err) {
    if (err instanceof AbortError && attempt < 3) {
      retryTimer = window.setTimeout(() => void loadPosters(attempt + 1), 160)
      return
    }
    // 静默降级
    loaded.value = true
  }
}

onMounted(() => {
  void loadPosters()
})
onBeforeUnmount(() => {
  if (retryTimer !== undefined) window.clearTimeout(retryTimer)
})

// 把 URL 列表分成 3 行，每行 8 张，不足则循环补齐
function sliceRow(start: number, count: number): string[] {
  if (urls.value.length === 0) return []
  const out: string[] = []
  for (let i = 0; i < count; i++) out.push(urls.value[(start + i) % urls.value.length])
  return out
}
const row1 = computed(() => sliceRow(0, 8))
const row2 = computed(() => sliceRow(7, 8))
const row3 = computed(() => sliceRow(14, 8))
</script>

<template>
  <div
    class="global-bg"
    :class="[`gb-variant-${props.variant}`, { 'is-loaded': loaded && urls.length > 0 }]"
    aria-hidden="true"
  >
    <div class="gb-wall">
      <div class="gb-row gb-row--left">
        <div
          v-for="(u, i) in row1"
          :key="'a' + i + '-' + u"
          class="gb-tile"
          :style="{ backgroundImage: `url(${u})` }"
        ></div>
        <div
          v-for="(u, i) in row1"
          :key="'b' + i + '-' + u"
          class="gb-tile"
          :style="{ backgroundImage: `url(${u})` }"
        ></div>
      </div>
      <div class="gb-row gb-row--right">
        <div
          v-for="(u, i) in row2"
          :key="'c' + i + '-' + u"
          class="gb-tile"
          :style="{ backgroundImage: `url(${u})` }"
        ></div>
        <div
          v-for="(u, i) in row2"
          :key="'d' + i + '-' + u"
          class="gb-tile"
          :style="{ backgroundImage: `url(${u})` }"
        ></div>
      </div>
      <div class="gb-row gb-row--left2">
        <div
          v-for="(u, i) in row3"
          :key="'e' + i + '-' + u"
          class="gb-tile"
          :style="{ backgroundImage: `url(${u})` }"
        ></div>
        <div
          v-for="(u, i) in row3"
          :key="'f' + i + '-' + u"
          class="gb-tile"
          :style="{ backgroundImage: `url(${u})` }"
        ></div>
      </div>
    </div>
    <div class="gb-overlay"></div>
    <div class="gb-noise"></div>
  </div>
</template>

<style scoped>
.global-bg {
  position: fixed;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  overflow: hidden;
  background: #050608;
}
.gb-wall {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 8px;
  transform: rotate(-6deg) scale(1.22) translateY(-2%);
  transform-origin: 50% 50%;
  filter: brightness(0.92) saturate(1.1);
  opacity: 0;
  transition: opacity 600ms ease-out;
}
.global-bg.is-loaded .gb-wall {
  opacity: 1;
}
.gb-row {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
  width: max-content;
  /* 每行提升为独立 GPU 合成层：marquee 平移时只搬运缓存层，
     避免带 filter 的全屏固定背景每帧整层重栅格化导致的黑屏闪烁/跳动。 */
  will-change: transform;
  backface-visibility: hidden;
}
.gb-row--left {
  animation: gb-left 35s linear infinite;
}
.gb-row--right {
  animation: gb-right 28s linear infinite;
}
.gb-row--left2 {
  animation: gb-left 42s linear infinite;
}
.gb-tile {
  width: 160px;
  height: 240px;
  flex-shrink: 0;
  background-size: cover;
  background-position: center;
  border-radius: 6px;
}
.gb-overlay {
  position: absolute;
  inset: 0;
  background:
    linear-gradient(
      105deg,
      rgba(8, 8, 8, 0.56) 0%,
      rgba(8, 8, 8, 0.2) 48%,
      rgba(8, 8, 8, 0.04) 100%
    ),
    linear-gradient(
      180deg,
      rgba(8, 8, 8, 0.04) 0%,
      rgba(8, 8, 8, 0.28) 50%,
      rgba(8, 8, 8, 0.85) 82%
    );
}
/* 明亮模式：统一的淡亮层（淡出色对齐页面底色 --bg #eef1f5 = rgb(238,241,245)，避免海报墙与页面色差接缝） */
:root[data-theme='light'] .gb-overlay {
  background:
    linear-gradient(
      180deg,
      rgba(238, 241, 245, 0.08) 0%,
      rgba(238, 241, 245, 0.34) 48%,
      rgba(238, 241, 245, 0.62) 82%
    ),
    linear-gradient(
      105deg,
      rgba(238, 241, 245, 0.4) 0%,
      rgba(238, 241, 245, 0.12) 48%,
      rgba(238, 241, 245, 0.03) 100%
    );
}

/* ============ dim variant：内容页氛围背景 ============
   海报墙退成"底噪"：整墙模糊 + 停流动 + 近乎全遮罩，
   只留隐约色块，不与前景表单/筛选/空态抢注意力。
   停动画后 blur 只算一次（静态层），规避流动时全屏 filter 每帧重栅格化的性能问题。 */
.gb-variant-dim .gb-wall {
  filter: brightness(0.5) saturate(0.8) blur(28px);
}
.gb-variant-dim .gb-row--left,
.gb-variant-dim .gb-row--right,
.gb-variant-dim .gb-row--left2 {
  animation: none;
}
.gb-variant-dim .gb-overlay {
  background:
    linear-gradient(
      180deg,
      rgba(8, 8, 8, 0.72) 0%,
      rgba(8, 8, 8, 0.82) 50%,
      rgba(8, 8, 8, 0.92) 100%
    );
}
:root[data-theme='light'] .gb-variant-dim .gb-wall {
  filter: brightness(1.05) saturate(0.75) blur(40px);
  opacity: 0.35;
}
:root[data-theme='light'] .gb-variant-dim .gb-overlay {
  background:
    linear-gradient(
      180deg,
      rgba(238, 241, 245, 0.82) 0%,
      rgba(238, 241, 245, 0.88) 50%,
      rgba(238, 241, 245, 0.95) 100%
    );
}

/* ============ noise texture：2% 噪点，玻璃拟态更"磨砂" ============ */
.gb-noise {
  position: absolute;
  inset: 0;
  pointer-events: none;
  opacity: 0.02;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
  background-repeat: repeat;
}
:root[data-theme='light'] .gb-noise {
  opacity: 0.03;
  mix-blend-mode: multiply;
}
@keyframes gb-left {
  from {
    transform: translateX(0);
  }
  to {
    transform: translateX(-50%);
  }
}
@keyframes gb-right {
  from {
    transform: translateX(-50%);
  }
  to {
    transform: translateX(0);
  }
}
@media (prefers-reduced-motion: reduce) {
  .gb-row--left,
  .gb-row--right,
  .gb-row--left2 {
    animation: none;
  }
  .gb-wall {
    transition: none;
  }
}
</style>
