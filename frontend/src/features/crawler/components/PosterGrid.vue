<script setup lang="ts">
// features/crawler/components/PosterGrid.vue —— 海报网格（空态 / 分页由 WallPage 负责）
// 网格连续排布，每天开头放一张和海报同尺寸的「日历牌」（日期大字 + 条数），不切成一行行留白；卡片按序依次浮入。
// 一页跨的天数太多（老数据一天一两条）时牌子比海报还抢眼，就不放了，卡片上的相对时间够用。
// skeleton 时渲染占位卡：占位不带 .poster-card，避免被当成真实海报计数（e2e 按 .poster-card 数卡）。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import PosterCard from './PosterCard.vue'
import { useCrawlerStore } from '../store'
import { groupPostersByDay, type PosterDayGroup } from '../utils'
import type { Poster } from '../api'
import type { WallDensity } from '../useWallDensity'

const props = withDefaults(defineProps<{ skeleton?: boolean; density?: WallDensity }>(), {
  skeleton: false,
  density: 'comfy',
})

const store = useCrawlerStore()
const { pagedPosters } = storeToRefs(store)

const emit = defineEmits<{
  open: [id: Poster['id']]
  deliver: [id: Poster['id']]
}>()

const MAX_DAY_TILES = 7

type GridCell =
  | { kind: 'tile'; key: string; group: PosterDayGroup<Poster>; recent: boolean }
  | { kind: 'poster'; key: string; poster: Poster; index: number }

const cells = computed<GridCell[]>(() => {
  const groups = groupPostersByDay(pagedPosters.value)
  const showTiles = groups.length <= MAX_DAY_TILES
  const out: GridCell[] = []
  let index = 0
  groups.forEach((group) => {
    if (showTiles) {
      out.push({ kind: 'tile', key: `day-${group.key}`, group, recent: group.top === '今天' })
    }
    group.items.forEach((poster) => out.push({ kind: 'poster', key: String(poster.id), poster, index: index++ }))
  })
  return out
})

// 两行占位：1400 宽 7 列，窄屏自动折成更多行
const SKELETON_COUNT = computed(() => (props.density === 'compact' ? 18 : 14))
</script>

<template>
  <section
    id="posterGrid"
    class="poster-grid"
    :class="{ 'is-compact': density === 'compact' }"
    aria-label="海报"
    :aria-busy="skeleton ? 'true' : 'false'"
  >
    <template v-if="skeleton">
      <div v-for="i in SKELETON_COUNT" :key="i" class="poster-skel" aria-hidden="true">
        <div class="poster-skel-frame"></div>
        <div class="poster-skel-line" style="width: 62%"></div>
        <div class="poster-skel-line" style="width: 92%"></div>
      </div>
    </template>
    <template v-else>
      <template v-for="c in cells" :key="c.key">
        <div
          v-if="c.kind === 'tile'"
          class="wall-day-tile"
          :class="{ 'is-recent': c.recent }"
          role="heading"
          aria-level="2"
          :aria-label="`${c.group.label}，${c.group.items.length} 条`"
        >
          <div class="wall-day-face" aria-hidden="true">
            <span class="wall-day-top">{{ c.group.top }}</span>
            <span class="wall-day-big">{{ c.group.big }}</span>
            <span class="wall-day-foot">
              <span v-if="c.group.weekday">{{ c.group.weekday }}</span>
              <span class="wall-day-count">{{ c.group.items.length }} 条</span>
            </span>
          </div>
        </div>
        <div v-else class="wall-day-cell" :style="`--i: ${c.index};`">
          <PosterCard :poster="c.poster" @open="emit('open', $event)" @deliver="emit('deliver', $event)" />
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
/* 2:3 与后端 cover 代理裁切一致；1400 宽 7 列（158px 起），紧凑 9 列（124px 起） */
.poster-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(158px, 1fr));
  gap: 28px 18px;
}
.poster-grid.is-compact {
  grid-template-columns: repeat(auto-fill, minmax(124px, 1fr));
  gap: 22px 14px;
}
/* 日历牌：和封面同比例，用发丝边 + 角落色晕代替实底；今天那张带强调色 */
.wall-day-tile {
  container-type: inline-size;
  min-width: 0;
}
.wall-day-face {
  position: relative;
  aspect-ratio: 2 / 3;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 9cqw 10cqw;
  border-radius: 10px;
  overflow: hidden;
  background:
    radial-gradient(120% 70% at 100% 0%, color-mix(in srgb, var(--text) 9%, transparent), transparent 70%),
    var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--border);
}
.is-recent .wall-day-face {
  background:
    radial-gradient(130% 80% at 100% 0%, color-mix(in srgb, var(--accent) 34%, transparent), transparent 68%),
    radial-gradient(100% 60% at 0% 100%, color-mix(in srgb, var(--accent2, var(--accent)) 16%, transparent), transparent 70%),
    var(--surface-1);
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--accent) 38%, var(--border)),
    0 18px 40px -26px var(--accent);
}
.wall-day-top {
  font-size: max(11px, 8.5cqw);
  font-weight: 650;
  letter-spacing: 0.02em;
  color: var(--muted);
}
.is-recent .wall-day-top {
  color: var(--accent);
}
.wall-day-big {
  font-size: 52cqw;
  line-height: 1;
  font-weight: 750;
  letter-spacing: -0.04em;
  font-variant-numeric: tabular-nums;
  background: linear-gradient(160deg, var(--text-strong) 20%, color-mix(in srgb, var(--text-strong) 28%, transparent));
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.is-recent .wall-day-big {
  background-image: linear-gradient(150deg, var(--text-strong) 15%, var(--accent));
}
.wall-day-foot {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  font-size: max(11px, 7.5cqw);
  color: var(--muted);
}
.wall-day-count {
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
/* 依次浮入：每张晚 18 ms，最多 0.5 s。
   只用缩小 + 淡入，不用向下位移：transform 会计入可滚动区域，下移会让末尾几张在动画期间
   把文档撑高，动画结束文档变矮、已经滚到底的 scrollY 会被浏览器夹回去 */
.wall-day-cell {
  min-width: 0;
  animation: posterIn 520ms var(--easing) both;
  animation-delay: min(calc(var(--i) * 18ms), 500ms);
}
@keyframes posterIn {
  from {
    opacity: 0;
    transform: scale(0.96);
  }
}
/* 减弱动效时整段不做：全局规则只把时长压到 0.01ms、不清延迟，fill-mode both 会让靠后的卡片
   在延迟里停在缩小 + 透明的起始帧，墙先空一下，位置也偏 2% */
@media (prefers-reduced-motion: reduce) {
  .wall-day-cell {
    animation: none;
  }
}
.poster-skel {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.poster-skel-frame {
  aspect-ratio: 2 / 3;
  border-radius: 10px;
  margin-bottom: 2px;
  background: linear-gradient(
    100deg,
    var(--surface-1) 30%,
    color-mix(in srgb, var(--accent) 12%, var(--surface-3)) 50%,
    var(--surface-1) 70%
  );
  background-size: 200% 100%;
  animation: posterSkel 1.4s linear infinite;
}
.poster-skel-line {
  height: 10px;
  border-radius: 4px;
  background: var(--surface-2);
}
@keyframes posterSkel {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}
@media (max-width: 767px) {
  .poster-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 18px 10px;
  }
  .poster-grid.is-compact {
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px 8px;
  }
}
</style>
