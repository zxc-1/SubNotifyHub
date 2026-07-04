<script setup lang="ts">
// components/PosterStrip.vue —— 订阅/榜单卡顶部海报（错落堆叠 · 杂志感）
// 最多 6 张海报以中心为基准错落张开（中间正、两侧旋转缩小），hover 单张回正放大浮起；
// 张数越多横向步长/旋转越收敛，铺满卡片左右不溢出。右下角「共 N 部」利用快照条目总数。
import { computed } from 'vue'
import type { SnapshotItem } from '../api'

interface Props {
  items?: SnapshotItem[]
  count?: number
}

const props = withDefaults(defineProps<Props>(), { count: 6, items: () => [] })

interface StackPoster {
  item: SnapshotItem
  style: Record<string, string>
}

// 取前 count 张有封面的，按距中心的偏移算出错落 transform（写入 CSS 变量供 hover 覆盖）。
// 张数多时密集小偏移铺满卡片左右：偏移/旋转随张数收敛，避免边缘转飞或缩没。
const visible = computed<StackPoster[]>(() => {
  const picked = (props.items ?? []).filter((x) => x && x.cover).slice(0, props.count)
  const n = picked.length
  const center = (n - 1) / 2
  // 张数越多，单张横向步长越小（整体跨度收敛在卡片内，形成部分重叠的扇形铺陈）。
  const step = n <= 3 ? 52 : n <= 4 ? 46 : n <= 5 ? 42 : 38
  const rotStep = n <= 3 ? 7 : n <= 4 ? 5 : 4
  return picked.map((item, i) => {
    const offset = i - center
    const abs = Math.abs(offset)
    return {
      item,
      style: {
        '--tx': `${offset * step}%`,
        '--rot': `${offset * rotStep}deg`,
        '--sc': `${(1 - abs * 0.045).toFixed(3)}`,
        '--z': `${20 - Math.round(abs * 2)}`,
      },
    }
  })
})

// 「共 N 部」用快照原始条目总数（含无封面的），更贴近榜单真实规模。
const totalCount = computed(() => (props.items ?? []).length)

function onImgError(e: Event): void {
  const img = e.target as HTMLImageElement
  const wrap = img.closest('.poster-card')
  if (wrap) wrap.classList.add('is-empty')
  img.style.display = 'none'
}
</script>

<template>
  <div v-if="visible.length" class="poster-stack">
    <div
      v-for="(p, idx) in visible"
      :key="`p-${idx}`"
      class="poster-card"
      :style="p.style"
    >
      <a
        v-if="p.item.url"
        :href="p.item.url"
        target="_blank"
        rel="noopener noreferrer"
        tabindex="-1"
      >
        <img
          :src="p.item.cover"
          :alt="p.item.title || ''"
          referrerpolicy="no-referrer"
          loading="lazy"
          @error="onImgError"
        />
      </a>
      <img
        v-else
        :src="p.item.cover"
        :alt="p.item.title || ''"
        referrerpolicy="no-referrer"
        loading="lazy"
        @error="onImgError"
      />
    </div>
    <span v-if="totalCount" class="poster-count">共 {{ totalCount }} 部</span>
  </div>
</template>

<style scoped>
/* 错落堆叠海报区私有样式（替代旧横排 .sub-card-posters）。
   全局 token（--accent/--accent-2/--radius-sm/--faint/--easing/--shadow-*）继承正常。
   每张 .poster-card 经 inline CSS 变量（--tx/--rot/--sc/--z）定位，hover 覆盖 transform/z-index。 */
.poster-stack {
  position: relative;
  height: 128px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 2px 0;
  padding: 0 18px;
}
.poster-card {
  position: absolute;
  top: 50%;
  left: 50%;
  height: 100%;
  aspect-ratio: 2 / 3;
  border-radius: var(--radius-sm);
  overflow: hidden;
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 8%, transparent), color-mix(in srgb, var(--accent-2) 4%, transparent));
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.32);
  z-index: var(--z);
  transform: translate(-50%, -50%) translateX(var(--tx)) rotate(var(--rot)) scale(var(--sc));
  transform-origin: center;
  transition:
    transform 280ms var(--easing),
    box-shadow 220ms var(--easing);
}
.poster-card img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.poster-card a {
  display: block;
  width: 100%;
  height: 100%;
}
/* hover 单张：回正、放大、浮到最前 */
.poster-card:hover {
  transform: translate(-50%, -50%) translateX(var(--tx)) rotate(0deg) scale(1.12);
  box-shadow: 0 10px 26px rgba(0, 0, 0, 0.45);
  z-index: 20;
}
.poster-card.is-empty {
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 5%, transparent), color-mix(in srgb, var(--accent-2) 3%, transparent));
}
.poster-card.is-empty::after {
  content: '—';
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--faint);
  font-size: var(--fs-sm);
}
/* 右下角「共 N 部」角标 */
.poster-count {
  position: absolute;
  right: 4px;
  bottom: 2px;
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--surface-1) 78%, transparent);
  border: 1px solid var(--border);
  color: var(--muted);
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 1.4;
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
  z-index: 25;
  pointer-events: none;
}
</style>
