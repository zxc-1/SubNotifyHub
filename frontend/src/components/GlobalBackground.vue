<script setup lang="ts">
// GlobalBackground.vue —— 全局 marquee 海报墙背景，挂在 App.vue 根层，所有页面共享。
import { ref, computed, onMounted } from 'vue'
import { useDashboardApi } from '@/features/dashboard/api'

const dashboardApi = useDashboardApi()
const urls = ref<string[]>([])

onMounted(async () => {
  try {
    const home = await dashboardApi.fetchHome()
    const raw = home.data.poster_wall_urls
    urls.value = Array.isArray(raw) ? raw.filter((u): u is string => typeof u === 'string' && u.length > 0) : []
  } catch {
    // 静默降级
  }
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
  <div class="global-bg" aria-hidden="true">
    <div class="gb-wall">
      <div class="gb-row gb-row--left">
        <div v-for="u in row1" :key="'a'+u" class="gb-tile" :style="{ backgroundImage: `url(${u})` }"></div>
        <div v-for="u in row1" :key="'b'+u" class="gb-tile" :style="{ backgroundImage: `url(${u})` }"></div>
      </div>
      <div class="gb-row gb-row--right">
        <div v-for="u in row2" :key="'c'+u" class="gb-tile" :style="{ backgroundImage: `url(${u})` }"></div>
        <div v-for="u in row2" :key="'d'+u" class="gb-tile" :style="{ backgroundImage: `url(${u})` }"></div>
      </div>
      <div class="gb-row gb-row--left2">
        <div v-for="u in row3" :key="'e'+u" class="gb-tile" :style="{ backgroundImage: `url(${u})` }"></div>
        <div v-for="u in row3" :key="'f'+u" class="gb-tile" :style="{ backgroundImage: `url(${u})` }"></div>
      </div>
    </div>
    <div class="gb-overlay"></div>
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
}
.gb-row {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
  width: max-content;
}
.gb-row--left  { animation: gb-left  35s linear infinite; }
.gb-row--right { animation: gb-right 28s linear infinite; }
.gb-row--left2 { animation: gb-left  42s linear infinite; }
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
    linear-gradient(105deg, rgba(8,8,8,0.42) 0%, rgba(8,8,8,0.12) 48%, rgba(8,8,8,0.02) 100%),
    linear-gradient(180deg, rgba(8,8,8,0.02) 0%, rgba(8,8,8,0.18) 50%, rgba(8,8,8,0.72) 82%);
}
/* 明亮模式：统一的淡亮层（所有页共享，亮度低于旧版主页专属 hero-overlay） */
:root[data-theme="light"] .gb-overlay {
  background:
    linear-gradient(180deg, rgba(248,250,252,0.06) 0%, rgba(248,250,252,0.40) 48%, rgba(248,250,252,0.72) 82%),
    linear-gradient(105deg, rgba(248,250,252,0.46) 0%, rgba(248,250,252,0.12) 48%, rgba(248,250,252,0.02) 100%);
}
@keyframes gb-left  { from { transform: translateX(0); }    to { transform: translateX(-50%); } }
@keyframes gb-right { from { transform: translateX(-50%); } to { transform: translateX(0); } }
@media (prefers-reduced-motion: reduce) {
  .gb-row--left, .gb-row--right, .gb-row--left2 { animation: none; }
}
</style>
