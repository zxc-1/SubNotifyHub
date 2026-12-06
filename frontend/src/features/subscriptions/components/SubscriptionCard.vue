<script setup lang="ts">
// features/subscriptions/components/SubscriptionCard.vue —— 订阅海报墙的一张卡（设计 6.2）
// 海报区：有海报（poster_url，#351）时用图，没有或加载失败时用按 TMDB ID 取色的底板 + 片名第一个字；
// 左上是来源，右上是进度环，最新一轮还没结束时底部显示任务状态。下面：名称、状态 · 年份 · 类型、
// 进度（STRM、待核实）、下次和上次运行。平时整张卡是去详情的链接；批量模式下变成勾选按钮，不跳详情。
import { computed, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import type { SubscriptionView } from '@/types/media'
import {
  artworkUrl,
  lastRunText,
  liveRun,
  nextRunText,
  originBadge,
  posterHue,
  progressView,
  subscriptionStatus,
  subscriptionTitle,
} from '../subscriptionView'
import ProgressRing from './ProgressRing.vue'

const props = withDefaults(
  defineProps<{
    sub: SubscriptionView
    now: number
    selectable?: boolean
    selected?: boolean
  }>(),
  { selectable: false, selected: false },
)
const emit = defineEmits<{ toggle: [id: string] }>()

const title = computed(() => subscriptionTitle(props.sub))
const status = computed(() => subscriptionStatus(props.sub))
const progress = computed(() => progressView(props.sub))
const live = computed(() => liveRun(props.sub))
const isTv = computed(() => props.sub.media_type === 'tv')
const initial = computed(() => Array.from(title.value.trim())[0] ?? '?')
const posterFailed = ref(false)
watch(
  () => props.sub.poster_url,
  () => {
    posterFailed.value = false
  },
)
const poster = computed(() => (posterFailed.value ? null : artworkUrl(props.sub.poster_url)))
const year = computed(() => (typeof props.sub.year === 'number' ? props.sub.year : null))
const nextLine = computed(() => {
  const text = nextRunText(props.sub, props.now)
  return props.sub.lifecycle === 'active' ? `下次 ${text}` : text
})
const lastLine = computed(() => {
  const text = lastRunText(props.sub, props.now)
  return text ? `上次 ${text}` : null
})
const rootAttrs = computed(() =>
  props.selectable
    ? { type: 'button', 'aria-pressed': props.selected ? 'true' : 'false' }
    : { to: `/admin/subscriptions/${encodeURIComponent(props.sub.subscription_id)}` },
)

function onClick(): void {
  if (props.selectable) emit('toggle', props.sub.subscription_id)
}
</script>

<template>
  <component
    :is="selectable ? 'button' : 'RouterLink'"
    v-bind="rootAttrs"
    class="sc m-card is-interactive"
    :class="{
      'is-selecting': selectable,
      'is-selected': selectable && selected,
      'is-archived': sub.lifecycle === 'archived',
    }"
    :data-subscription="sub.subscription_id"
    @click="onClick"
  >
    <div
      class="sc-poster"
      :class="{ 'has-image': poster }"
      :style="{ '--sc-hue': String(posterHue(sub.tmdb_id)) }"
    >
      <span class="sc-plate" data-test="plate" aria-hidden="true">{{ initial }}</span>
      <img
        v-if="poster"
        class="sc-img"
        data-test="poster"
        :src="poster"
        alt=""
        loading="lazy"
        decoding="async"
        referrerpolicy="no-referrer"
        @error="posterFailed = true"
      />
      <Icon class="sc-type" :name="isTv ? 'tv' : 'film'" :size="14" />
      <span v-if="selectable" class="sc-check" aria-hidden="true">
        <Icon name="check" :size="14" :stroke-width="3" />
      </span>
      <span v-else class="sc-origin" data-test="origin">{{ originBadge(sub.created_origin) }}</span>
      <ProgressRing class="sc-ring" :ratio="progress.ratio" />
      <span v-if="live" class="sc-live" data-test="live">
        <JobStatus :state="sub.latest_job_state ?? ''" />
      </span>
    </div>
    <div class="sc-body">
      <h3 class="sc-title" :title="title">{{ title }}</h3>
      <p class="sc-meta">
        <span class="sc-status" :class="`is-${status.tone}`" data-test="status">{{
          status.label
        }}</span>
        <span aria-hidden="true">·</span>
        <template v-if="year">
          <span class="m-num" data-test="year">{{ year }}</span>
          <span aria-hidden="true">·</span>
        </template>
        <span>{{ isTv ? '剧集' : '电影' }}</span>
      </p>
      <p class="sc-progress m-num">
        <span data-test="progress">{{ progress.text }}</span>
        <span v-if="progress.strm > 0" data-test="strm">STRM {{ progress.strm }}</span>
        <span v-if="progress.unknown > 0" class="sc-warn" data-test="unknown">{{
          isTv ? `${progress.unknown} 集待核实` : '待核实'
        }}</span>
      </p>
      <p class="sc-run" data-test="next-run">{{ nextLine }}</p>
      <p v-if="lastLine" class="sc-run" data-test="last-run">{{ lastLine }}</p>
    </div>
  </component>
</template>

<style scoped>
.sc {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 0;
  border-radius: var(--radius-lg);
  overflow: hidden;
  color: inherit;
  text-align: left;
  text-decoration: none;
  font: inherit;
}
.sc.is-archived {
  opacity: 0.62;
}
.sc.is-selected {
  box-shadow:
    0 0 0 2px var(--accent),
    var(--m-card-shadow-hover);
}
.sc-poster {
  position: relative;
  aspect-ratio: 2 / 3;
  display: grid;
  place-items: center;
  overflow: hidden;
  background:
    radial-gradient(120% 80% at 20% 0%, hsl(var(--sc-hue) 70% 62% / 0.35), transparent 60%),
    linear-gradient(160deg, hsl(var(--sc-hue) 40% 28%), hsl(calc(var(--sc-hue) + 40) 36% 12%));
}
.sc-poster::after {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(180deg, transparent 55%, rgba(6, 7, 10, 0.72));
  box-shadow: inset 0 0 0 1px var(--m-poster-ring);
}
.sc-plate {
  font-size: clamp(44px, 9vw, 68px);
  font-weight: 700;
  line-height: 1;
  color: rgba(255, 255, 255, 0.82);
  text-shadow: 0 6px 24px hsl(var(--sc-hue) 80% 40% / 0.55);
  transition: transform 0.5s var(--easing);
}
.sc.is-interactive:hover .sc-plate {
  transform: scale(1.06);
}
.sc-poster.has-image .sc-plate {
  visibility: hidden;
}
.sc-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 0.5s var(--easing);
}
.sc.is-interactive:hover .sc-img {
  transform: scale(1.04);
}
.sc-type {
  position: absolute;
  right: 10px;
  bottom: 10px;
  z-index: 1;
  color: rgba(255, 255, 255, 0.6);
}
.sc-origin,
.sc-check {
  position: absolute;
  left: 8px;
  top: 8px;
  z-index: 1;
  height: 22px;
  padding: 0 8px;
  border-radius: 6px;
  display: inline-flex;
  align-items: center;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: rgba(255, 255, 255, 0.92);
  background: rgba(10, 10, 14, 0.55);
  border: 1px solid rgba(255, 255, 255, 0.14);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}
.sc-check {
  width: 24px;
  height: 24px;
  padding: 0;
  justify-content: center;
  border-radius: 50%;
  color: transparent;
}
.sc.is-selected .sc-check {
  color: var(--text-on-accent);
  background: linear-gradient(135deg, var(--accent-2), var(--accent));
  border-color: transparent;
}
.sc-ring {
  position: absolute;
  right: 8px;
  top: 8px;
  z-index: 1;
  border-radius: 50%;
  background: rgba(10, 10, 14, 0.55);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}
.sc-live {
  position: absolute;
  left: 8px;
  bottom: 8px;
  z-index: 1;
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(10, 10, 14, 0.62);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}
.sc-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px 12px;
  min-width: 0;
}
.sc-title {
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.sc-meta,
.sc-progress,
.sc-run {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 0 6px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sc-progress {
  color: var(--m-text-2);
}
.sc-run {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  display: block;
}
.sc-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--m-text-2);
}
.sc-status::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--m-text-3);
}
.sc-status.is-info::before {
  background: var(--accent-2);
  box-shadow: 0 0 8px var(--accent-2);
}
.sc-status.is-success::before {
  background: var(--state-success);
}
.sc-status.is-warning::before {
  background: var(--state-warning);
}
.sc-warn {
  color: var(--state-warning);
}
@media (prefers-reduced-motion: reduce) {
  .sc-plate {
    transition: none;
  }
}
</style>
