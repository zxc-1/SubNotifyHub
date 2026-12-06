<script setup lang="ts">
// features/subscriptions/components/SubscriptionHero.vue —— 订阅详情的顶部（设计 6.2）
// 背景和海报用 backdrop_url / poster_url（#351），没有或加载失败时用按 TMDB ID 取色的底板；名称、原名、
// 年份、类型、TMDB 链接、来源、状态、最新一轮的任务状态；进度；下次和上次运行、存到哪、搜索来源
// （用到的和排除的、原因）、提醒。动作按钮由页面放进 actions 插槽。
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
  reasonText,
  searchSourceLabel,
  subscriptionStatus,
  subscriptionTitle,
} from '../subscriptionView'
import ProgressRing from './ProgressRing.vue'

const props = defineProps<{ sub: SubscriptionView; now: number; bindingLabel: string | null }>()
const emit = defineEmits<{ openJob: [jobId: string] }>()

const title = computed(() => subscriptionTitle(props.sub))
const original = computed(() => (title.value !== props.sub.title ? props.sub.title : null))
const isTv = computed(() => props.sub.media_type === 'tv')
const status = computed(() => subscriptionStatus(props.sub))
const progress = computed(() => progressView(props.sub))
const live = computed(() => liveRun(props.sub))
const initial = computed(() => Array.from(title.value.trim())[0] ?? '?')
const hue = computed(() => String(posterHue(props.sub.tmdb_id)))
const failed = ref({ poster: false, backdrop: false })
watch(
  () => [props.sub.poster_url, props.sub.backdrop_url],
  () => {
    failed.value = { poster: false, backdrop: false }
  },
)
const poster = computed(() => (failed.value.poster ? null : artworkUrl(props.sub.poster_url)))
const backdrop = computed(() => (failed.value.backdrop ? null : artworkUrl(props.sub.backdrop_url)))
const year = computed(() => (typeof props.sub.year === 'number' ? props.sub.year : null))
const tmdbUrl = computed(
  () => `https://www.themoviedb.org/${props.sub.media_type}/${props.sub.tmdb_id}`,
)
const lastRun = computed(() => lastRunText(props.sub, props.now) ?? '还没跑过')
const rootId = computed(() => {
  const value = props.sub.target.root_id
  return typeof value === 'string' ? value : null
})
const sources = computed(() => (props.sub.effective_sources ?? []).map(searchSourceLabel))
const excluded = computed(() =>
  (props.sub.excluded_sources ?? []).map((entry) => {
    const id = typeof entry.source_id === 'string' ? entry.source_id : '?'
    const reason = typeof entry.reason === 'string' ? entry.reason : ''
    return `${searchSourceLabel(id)}：${reasonText(reason) ?? '不可用'}`
  }),
)
const WARNINGS: Record<string, string> = {
  SEARCH_NOT_CONFIGURED: '没有可用的搜索来源，运行时不会自动搜索（自选链接照常用）',
}
const warnings = computed(() =>
  (props.sub.warnings ?? []).map((code) => WARNINGS[code] ?? reasonText(code) ?? code),
)
</script>

<template>
  <header class="sh" :style="{ '--sh-hue': hue }">
    <div class="sh-backdrop" :class="{ 'has-image': backdrop }" aria-hidden="true">
      <img
        v-if="backdrop"
        class="sh-backdrop-img"
        data-test="backdrop"
        :src="backdrop"
        alt=""
        decoding="async"
        referrerpolicy="no-referrer"
        @error="failed = { ...failed, backdrop: true }"
      />
    </div>
    <div class="sh-main">
      <div class="sh-plate" :class="{ 'has-image': poster }" aria-hidden="true">
        <span>{{ initial }}</span>
        <img
          v-if="poster"
          class="sh-poster-img"
          data-test="poster"
          :src="poster"
          alt=""
          decoding="async"
          referrerpolicy="no-referrer"
          @error="failed = { ...failed, poster: true }"
        />
        <Icon class="sh-type" :name="isTv ? 'tv' : 'film'" :size="16" />
      </div>
      <div class="sh-info">
        <div class="sh-badges">
          <span class="sh-status" :class="`is-${status.tone}`" data-test="status">{{
            status.label
          }}</span>
          <span class="sh-chip" data-test="origin">{{ originBadge(sub.created_origin) }}</span>
          <span v-if="year" class="sh-chip m-num" data-test="year">{{ year }}</span>
          <span class="sh-chip">{{ isTv ? '剧集' : '电影' }}</span>
          <a
            class="sh-chip sh-link"
            data-test="tmdb"
            :href="tmdbUrl"
            target="_blank"
            rel="noopener noreferrer"
          >
            TMDB {{ sub.tmdb_id }}<Icon name="external" :size="12" />
          </a>
        </div>
        <h1 class="sh-title">{{ title }}</h1>
        <p v-if="original" class="sh-original" data-test="original">{{ original }}</p>
        <div v-if="live" class="sh-live" data-test="live">
          <JobStatus :state="sub.latest_job_state ?? ''" />
          <button
            v-if="sub.latest_job_id"
            type="button"
            class="sh-open"
            data-test="open-latest"
            @click="emit('openJob', sub.latest_job_id)"
          >
            查看这一轮
          </button>
        </div>
        <div class="sh-actions">
          <slot name="actions" />
        </div>
      </div>
      <div class="sh-progress" data-test="progress">
        <ProgressRing :ratio="progress.ratio" :size="64" />
        <div class="sh-progress-text">
          <b class="m-num">{{ progress.text }}</b>
          <span v-if="progress.strm > 0">STRM {{ progress.strm }}</span>
          <span v-if="progress.unknown > 0" class="sh-warn">{{
            isTv ? `${progress.unknown} 集待核实` : '待核实'
          }}</span>
        </div>
      </div>
    </div>

    <dl class="sh-facts">
      <div data-fact="next">
        <dt>下次运行</dt>
        <dd>{{ nextRunText(sub, now) }}</dd>
      </div>
      <div data-fact="last">
        <dt>上次运行</dt>
        <dd>{{ lastRun }}</dd>
      </div>
      <div data-fact="target">
        <dt>存到</dt>
        <dd>
          {{ bindingLabel ?? String(sub.target.binding_id ?? '') }}
          <span v-if="rootId" class="sh-muted">· 目录 ID {{ rootId }}</span>
        </dd>
      </div>
      <div data-fact="sources">
        <dt>搜索来源</dt>
        <dd>
          {{ sources.length > 0 ? sources.join('、') : '没有' }}
          <span v-if="excluded.length > 0" class="sh-muted"
            >（不用：{{ excluded.join('；') }}）</span
          >
        </dd>
      </div>
    </dl>
    <p v-if="warnings.length > 0" class="sh-warnings" data-test="warnings" role="status">
      <Icon name="alert" :size="14" />{{ warnings.join('；') }}
    </p>
  </header>
</template>

<style scoped>
.sh {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  margin: 14px 0 18px;
  padding: 22px 24px 18px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--m-line);
}
.sh-backdrop {
  position: absolute;
  inset: 0;
  z-index: -1;
  background:
    radial-gradient(90% 120% at 0% 0%, hsl(var(--sh-hue) 70% 55% / 0.32), transparent 60%),
    radial-gradient(
      70% 90% at 100% 100%,
      hsl(calc(var(--sh-hue) + 50) 70% 50% / 0.18),
      transparent 60%
    ),
    linear-gradient(160deg, hsl(var(--sh-hue) 30% 14%), hsl(calc(var(--sh-hue) + 40) 25% 8%));
}
:root[data-theme='light'] .sh-backdrop {
  background:
    radial-gradient(90% 120% at 0% 0%, hsl(var(--sh-hue) 80% 70% / 0.35), transparent 60%),
    linear-gradient(160deg, hsl(var(--sh-hue) 40% 96%), hsl(calc(var(--sh-hue) + 40) 35% 90%));
}
/* 背景图压暗、往左淡出，文字和按钮照样看得清；取色底板留在下面当底 */
.sh-backdrop-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 25%;
  opacity: 0.38;
  -webkit-mask-image: linear-gradient(90deg, transparent, #000 45%);
  mask-image: linear-gradient(90deg, transparent, #000 45%);
}
:root[data-theme='light'] .sh-backdrop-img {
  opacity: 0.22;
}
.sh-main {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr) auto;
  gap: 20px;
  align-items: start;
}
.sh-plate {
  position: relative;
  aspect-ratio: 2 / 3;
  border-radius: var(--radius-md);
  display: grid;
  place-items: center;
  font-size: 52px;
  font-weight: 700;
  color: rgba(255, 255, 255, 0.85);
  background:
    radial-gradient(120% 80% at 20% 0%, hsl(var(--sh-hue) 70% 62% / 0.4), transparent 60%),
    linear-gradient(160deg, hsl(var(--sh-hue) 40% 30%), hsl(calc(var(--sh-hue) + 40) 36% 13%));
  box-shadow:
    inset 0 0 0 1px rgba(255, 255, 255, 0.1),
    0 18px 40px -20px hsl(var(--sh-hue) 70% 30%);
}
.sh-plate.has-image > span {
  visibility: hidden;
}
.sh-poster-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: inherit;
}
.sh-type {
  position: absolute;
  right: 8px;
  bottom: 8px;
  z-index: 1;
  color: rgba(255, 255, 255, 0.6);
}
.sh-info {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.sh-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.sh-chip,
.sh-status {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 22px;
  padding: 0 9px;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--m-text-2);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
  text-decoration: none;
}
.sh-link:hover {
  color: var(--m-text);
}
.sh-status.is-info {
  color: var(--m-text);
  border-color: color-mix(in srgb, var(--accent-2) 50%, var(--m-line));
}
.sh-status.is-success {
  color: var(--state-success);
}
.sh-status.is-warning {
  color: var(--state-warning);
}
.sh-title {
  margin: 0;
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--m-text);
}
.sh-original {
  margin: -4px 0 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.sh-live {
  display: flex;
  align-items: center;
  gap: 10px;
}
.sh-open {
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  font-size: var(--fs-sm);
  color: var(--accent);
  cursor: pointer;
}
.sh-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
}
.sh-progress {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: rgba(10, 10, 14, 0.35);
  border: 1px solid var(--m-line);
}
:root[data-theme='light'] .sh-progress {
  background: rgba(255, 255, 255, 0.6);
}
.sh-progress :deep(.pr-text) {
  font-size: 13px;
}
.sh-progress-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sh-progress-text b {
  font-size: var(--fs-base);
  color: var(--m-text);
}
.sh-warn {
  color: var(--state-warning);
}
.sh-facts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 10px 24px;
  margin: 18px 0 0;
  padding-top: 14px;
  border-top: 1px solid var(--m-line);
}
.sh-facts dt {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sh-facts dd {
  margin: 2px 0 0;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.sh-muted {
  color: var(--m-text-3);
}
.sh-warnings {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 12px 0 0;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
@media (max-width: 768px) {
  .sh {
    padding: 16px;
  }
  .sh-main {
    grid-template-columns: 84px minmax(0, 1fr);
  }
  .sh-progress {
    grid-column: 1 / -1;
  }
  .sh-title {
    font-size: 21px;
  }
}
</style>
