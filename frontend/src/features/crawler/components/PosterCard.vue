<script setup lang="ts">
// features/crawler/components/PosterCard.vue —— 海报卡：2:3 封面 + 图下两行信息
// 结构：.poster-card > .poster-frame[封面 / 唯一角标 / 快投] + .poster-meta[番号·时间 / 标题]
// 交互：整卡点击区是一层铺满的 .poster-hit 按钮（不再嵌套交互元素）；快投按钮压在其上。
// 角标只标需要注意的状态（已入库 > 投递中 > 投递失败 > 已投递），「新」不打标。
// 悬停时卡片下方晕开一层同一张封面的虚化光（.poster-glow），封面上扫过一道高光。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import PosterImage from './PosterImage.vue'
import type { Poster } from '../api'
import { ageShort, canDeliver, displayTitle, posterPill, primaryNumber } from '../utils'
import type { PosterPill } from '../utils'
import { sourceLabel } from '../sourceMap'

interface Props {
  poster: Poster
}
const props = defineProps<Props>()

const emit = defineEmits<{
  open: [id: Poster['id']]
  deliver: [id: Poster['id']]
}>()

const PILL_LABEL: Record<PosterPill, string> = {
  lib: '已入库',
  queued: '投递中',
  failed: '投递失败',
  delivered: '已投递',
}

// chip 只展示收敛后的主番号（去逗号双写法/过量前导零），完整番号留详情页。
const numberText = computed(() => primaryNumber(props.poster.number))
// 无番号（国内/欧美等板块）时第一行退回板块名，弱化显示。
const headText = computed(() => numberText.value || String(props.poster.section ?? ''))
// 标题剥离开头冗余的 番号/[BT]/(来源) 噪声，番号已在第一行。
const titleText = computed(() => displayTitle(props.poster.title, props.poster.number))
const age = computed(() => ageShort(props.poster.ts))
const pill = computed(() => posterPill(props.poster))
const canQuickDeliver = computed(() => canDeliver(props.poster))
const isRetry = computed(() => props.poster.status === 'failed')
// 氛围光直接复用本地封面代理（浏览器已缓存，不多发请求）；站外地址有防盗链，不铺
const glowStyle = computed(() => {
  const cover = String(props.poster.cover ?? '')
  if (!cover.startsWith('/')) return null
  return { '--cover': `url("${cover.replace(/"/g, '%22')}")` }
})
const quickLabel = computed(() => (isRetry.value ? '重新投递' : '投递'))
// 用户可见来源统一走 sourceLabel，可访问名称里也不裸露 canonical id。
const ariaLabel = computed(() => {
  const parts = [headText.value, titleText.value].filter(Boolean).join(' ')
  return `${parts}（${sourceLabel(String(props.poster.source ?? ''))}）`
})

function onKey(e: KeyboardEvent): void {
  if (e.key.toLowerCase() !== 'd') return
  e.preventDefault()
  if (canQuickDeliver.value) emit('deliver', props.poster.id)
}
</script>

<template>
  <article class="poster-card" :data-id="poster.id">
    <span v-if="glowStyle" class="poster-glow" :style="glowStyle" aria-hidden="true"></span>
    <div class="poster-frame">
      <PosterImage class="poster-cover" :src="poster.cover" alt="" />
      <button
        type="button"
        class="poster-hit"
        :aria-label="ariaLabel"
        @click="emit('open', poster.id)"
        @keydown="onKey"
      ></button>
      <span v-if="pill" class="poster-pill" :class="`is-${pill}`"><i aria-hidden="true"></i>{{ PILL_LABEL[pill] }}</span>
      <button
        v-if="canQuickDeliver"
        type="button"
        class="poster-quick"
        data-act="deliver"
        :aria-label="quickLabel"
        :title="isRetry ? '重新投递' : '投递（D）'"
        @click.stop="emit('deliver', poster.id)"
      >
        <Icon :name="isRetry ? 'refresh' : 'export'" :size="16" />
      </button>
    </div>
    <div class="poster-meta">
      <div class="poster-meta-top">
        <span class="poster-num" :class="{ 'is-kind': !numberText }">{{ headText }}</span>
        <span v-if="age" class="poster-age">{{ age }}</span>
      </div>
      <div v-if="titleText" class="poster-title">{{ titleText }}</div>
    </div>
  </article>
</template>

<style scoped>
/* .poster-card 类名保留（e2e 依赖），但 shell.css 有给首页「最近入库」用的全局 .poster-card 规则：
   hover 时整卡 translate+scale，并用 position:absolute 的 ::after 光晕盖住卡片。
   本卡的点击区是内层 .poster-hit，那层光晕会挡住点击（mousedown/mouseup 命中不同元素，click 丢失），
   所以在这里中和掉：卡片自身建定位上下文、不做整卡变换，光晕不渲染。 */
.poster-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  transition: none;
}
.poster-card:hover {
  transform: none;
  box-shadow: none;
}
.poster-card::after {
  content: none;
}
.poster-frame {
  position: relative;
  z-index: 1;
  aspect-ratio: 2 / 3;
  border-radius: 10px;
  overflow: hidden;
  background: var(--surface-2);
  box-shadow:
    0 1px 2px rgba(0, 0, 0, 0.35),
    0 10px 26px -14px rgba(0, 0, 0, 0.7);
  transition:
    transform 320ms var(--easing),
    box-shadow 320ms var(--easing);
}
/* 氛围光：同一张封面放大虚化垫在卡片下面，悬停时晕出来，颜色跟着封面走 */
.poster-glow {
  position: absolute;
  inset: 6% 4% auto;
  aspect-ratio: 2 / 3;
  z-index: 0;
  border-radius: 18px;
  background: var(--cover) center / cover no-repeat;
  filter: blur(26px) saturate(1.6);
  opacity: 0;
  transform: translateY(14px) scale(0.92);
  transition:
    opacity 420ms var(--easing),
    transform 420ms var(--easing);
  pointer-events: none;
}
.poster-card:hover .poster-glow,
.poster-card:focus-within .poster-glow {
  opacity: 0.85;
  transform: translateY(20px) scale(1.1);
}
:root[data-theme='light'] .poster-card:hover .poster-glow,
:root[data-theme='light'] .poster-card:focus-within .poster-glow {
  opacity: 0.5;
}
/* 扫光：悬停时一道斜向高光从左上划过 */
.poster-frame::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 1;
  background: linear-gradient(115deg, transparent 32%, rgba(255, 255, 255, 0.22) 46%, transparent 60%);
  transform: translateX(-120%);
  pointer-events: none;
}
.poster-card:hover .poster-frame::before {
  transform: translateX(120%);
  transition: transform 900ms var(--easing);
}
/* 内描边：压在封面上的一圈细光，代替硬边框 */
.poster-frame::after {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 1;
  border-radius: inherit;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.08);
  pointer-events: none;
}
:root[data-theme='light'] .poster-frame {
  box-shadow:
    0 1px 2px rgba(15, 23, 42, 0.1),
    0 12px 26px -16px rgba(15, 23, 42, 0.4);
}
.poster-cover {
  position: absolute;
  inset: 0;
}
.poster-cover :deep(img) {
  transition: transform 500ms var(--easing);
}
.poster-card:hover .poster-frame,
.poster-card:focus-within .poster-frame {
  transform: translateY(-4px);
  box-shadow:
    0 2px 4px rgba(0, 0, 0, 0.4),
    0 24px 42px -16px rgba(0, 0, 0, 0.8);
}
.poster-card:hover .poster-cover :deep(img) {
  transform: scale(1.035);
}
.poster-hit {
  position: absolute;
  inset: 0;
  z-index: 2;
  width: 100%;
  height: 100%;
  padding: 0;
  border: 0;
  border-radius: inherit;
  background: transparent;
  cursor: pointer;
}
.poster-hit:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
/* 角标：统一暗玻璃 + 小色点，一张卡最多一个 */
.poster-pill {
  position: absolute;
  top: 8px;
  left: 8px;
  z-index: 3;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 9px 0 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  color: #fff;
  background: rgba(10, 10, 12, 0.55);
  backdrop-filter: blur(10px) saturate(1.4);
  -webkit-backdrop-filter: blur(10px) saturate(1.4);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.14);
  pointer-events: none;
}
.poster-pill i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.poster-pill.is-lib i {
  background: #34d399;
}
.poster-pill.is-queued i {
  background: #60a5fa;
  animation: posterPulse 1.6s ease-in-out infinite;
}
.poster-pill.is-failed i {
  background: #f87171;
}
.poster-pill.is-delivered {
  color: rgba(255, 255, 255, 0.82);
}
.poster-pill.is-delivered i {
  background: rgba(255, 255, 255, 0.55);
}
@keyframes posterPulse {
  50% {
    opacity: 0.35;
  }
}
/* 快投：悬停 / 键盘聚焦时浮现；触屏常显 */
.poster-quick {
  position: absolute;
  right: 8px;
  bottom: 8px;
  z-index: 3;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: rgba(10, 10, 12, 0.55);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.16);
  opacity: 0;
  transform: translateY(4px);
  transition:
    opacity 200ms var(--easing),
    transform 200ms var(--easing),
    background var(--motion-fast) var(--easing),
    color var(--motion-fast) var(--easing);
}
.poster-card:hover .poster-quick,
.poster-card:focus-within .poster-quick {
  opacity: 1;
  transform: none;
}
.poster-quick:hover {
  color: var(--text-on-accent);
  background: var(--accent);
  box-shadow: none;
}
.poster-quick:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
@media (hover: none) {
  .poster-quick {
    width: 30px;
    height: 30px;
    opacity: 1;
    transform: none;
  }
}
@media (hover: none), (prefers-reduced-motion: reduce) {
  .poster-glow,
  .poster-frame::before {
    display: none;
  }
}
@media (prefers-reduced-transparency: reduce) {
  .poster-pill,
  .poster-quick {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
    background: rgba(10, 10, 12, 0.85);
  }
}
.poster-meta {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  padding: 0 2px;
}
.poster-meta-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.poster-num {
  min-width: 0;
  font-size: var(--fs-base);
  font-weight: 650;
  letter-spacing: 0.02em;
  font-variant-numeric: tabular-nums;
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.poster-num.is-kind {
  font-weight: 500;
  color: var(--muted);
}
.poster-age {
  flex: none;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.poster-title {
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
/* 窄屏 3 列：番号尾段才是区分位（FC2-PPV-49xxxxx），宁可缩字号也不截尾 */
@media (max-width: 767px) {
  .poster-num {
    font-size: var(--fs-xs);
    letter-spacing: 0;
  }
  .poster-age {
    display: none;
  }
  .poster-title {
    font-size: var(--fs-xs);
  }
}
</style>
