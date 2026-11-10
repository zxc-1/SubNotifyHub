<script setup lang="ts">
// features/hotlist/components/BuiltinCard.vue —— 发现榜单的一张榜单卡
// 顶部：前 5 张封面拼条（不足 5 张用类型占位补齐，卡片等高），有条目时可点开条目抽屉。
// 下方：类型图标 · 榜单名（list_key 进 title）· 已订阅；抓到前几名与更新时间；前三名；订阅 / 取消订阅 · 豆瓣。
// 「已订阅」只看默认会话，订阅 / 取消订阅也只作用于默认会话那一条（由页面传入）。
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import type { Builtin, Snapshot } from '../api'
import { relativeTime } from '../utils'
import { fetchError, listKind, posterKind, ratingInfo } from '../hotlistView'

const props = withDefaults(
  defineProps<{
    builtin: Builtin
    snapshot?: Snapshot | null
    subscribed?: boolean
    /** 这一张卡正在订阅 / 取消订阅 */
    busy?: boolean
    /** 有默认会话（TG_CHAT_ID）才能一键订阅 */
    canSubscribe?: boolean
  }>(),
  { snapshot: null, subscribed: false, busy: false, canSubscribe: true },
)
const emit = defineEmits<{ subscribe: []; unsubscribe: []; view: [] }>()

const COVER_SLOTS = 5

const title = computed(() => props.builtin.title || props.builtin.key)
const kind = computed(() => listKind(props.builtin.key))
const pKind = computed(() => posterKind(props.builtin.key))
const items = computed(() => props.snapshot?.last_items ?? [])
const viewable = computed(() => items.value.length > 0)
const covers = computed(() => Array.from({ length: COVER_SLOTS }, (_, i) => items.value[i] ?? null))
const backdrop = computed(() => items.value.find((it) => it.cover)?.cover || null)
const top3 = computed(() => items.value.slice(0, 3).map((it, i) => ({ it, rank: Number(it.rank) || i + 1, rating: ratingInfo(it.rating) })))
const err = computed(() => fetchError(props.snapshot))
const meta = computed(() => {
  if (!viewable.value) return '还没抓到条目，抓到后这里自动显示'
  const ts = props.snapshot?.last_success_ts
  return ts ? `前 ${items.value.length} 名 · 更新于 ${relativeTime(ts)}` : `前 ${items.value.length} 名`
})
const doubanUrl = computed(() => props.builtin.url || `https://m.douban.com/subject_collection/${encodeURIComponent(props.builtin.key)}/`)

function onView(): void {
  if (viewable.value) emit('view')
}
</script>

<template>
  <article class="builtin-card m-card" :class="{ 'is-subscribed': subscribed }" :data-key="builtin.key">
    <div
      class="bc-cover"
      :class="{ 'is-viewable': viewable }"
      :role="viewable ? 'button' : undefined"
      :tabindex="viewable ? 0 : undefined"
      :aria-label="viewable ? `查看「${title}」前 ${items.length} 名` : undefined"
      @click="onView"
      @keydown.enter.prevent="onView"
      @keydown.space.prevent="onView"
    >
      <img v-if="backdrop" class="bc-cover-bg" :src="backdrop" alt="" aria-hidden="true" referrerpolicy="no-referrer" />
      <div class="bc-cover-row">
        <MediaPoster v-for="(it, i) in covers" :key="i" :src="it?.cover || null" :alt="it?.title || ''" :kind="pKind" referrer-policy="no-referrer" />
      </div>
    </div>

    <div class="bc-body">
      <header class="bc-head">
        <span class="bc-kind" :title="kind.label" aria-hidden="true"><Icon :name="kind.icon" :size="16" /></span>
        <h3 class="bc-name" :title="`${title}（${builtin.key}）`">{{ title }}</h3>
        <span v-if="subscribed" class="bc-status"><Icon name="check" :size="12" :stroke-width="2.4" />已订阅</span>
      </header>
      <p class="bc-meta">{{ meta }}</p>
      <p v-if="err" class="bc-err" :title="err.full || undefined"><Icon name="alert" :size="13" />最近一次抓取失败 · {{ err.reason }}</p>

      <ol v-if="top3.length" class="bc-top">
        <li v-for="t in top3" :key="`${t.rank}-${t.it.title}`">
          <span class="bc-top-rank m-num">{{ t.rank }}</span>
          <span class="bc-top-name" :title="t.it.title || ''">{{ t.it.title || '—' }}</span>
          <span v-if="t.rating" class="m-rating" :class="t.rating.tone">{{ t.rating.text }}</span>
          <span v-else class="bc-top-unrated">—</span>
        </li>
      </ol>

      <div class="bc-actions">
        <button v-if="subscribed" type="button" class="m-btn m-btn-ghost m-btn-sm bc-unsub" :disabled="busy" :aria-busy="busy || undefined" @click="emit('unsubscribe')">
          {{ busy ? '取消中…' : '取消订阅' }}
        </button>
        <button
          v-else
          type="button"
          class="m-btn m-btn-glass m-btn-sm bc-sub"
          :disabled="busy || !canSubscribe"
          :aria-busy="busy || undefined"
          :title="canSubscribe ? '订阅到默认会话，复制一份默认规则' : '没有默认会话（TG_CHAT_ID），用页头「链接订阅」手动填 Chat ID'"
          @click="emit('subscribe')"
        >
          <Icon :name="busy ? 'refresh' : 'plus'" :size="14" :class="{ 'is-spinning': busy }" />{{ busy ? '订阅中…' : '订阅' }}
        </button>
        <a class="m-btn m-btn-ghost m-btn-sm bc-douban" :href="doubanUrl" target="_blank" rel="noopener noreferrer" :title="`在豆瓣打开「${title}」`">
          豆瓣<Icon name="external" :size="12" />
        </a>
      </div>
    </div>
  </article>
</template>

<style scoped>
.builtin-card {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
/* 封面拼条：首张封面放大虚化做底，5 张海报压在上面；颜色来自海报 */
.bc-cover {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  padding: 16px 16px 8px;
}
.bc-cover.is-viewable {
  cursor: pointer;
}
.bc-cover.is-viewable:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.bc-cover-bg {
  position: absolute;
  inset: -30px;
  z-index: -1;
  width: calc(100% + 60px);
  height: calc(100% + 60px);
  /* 全局 img 有 max-width: 100%，不解开右边会缺一条 */
  max-width: none;
  object-fit: cover;
  filter: blur(30px) saturate(1.15) brightness(0.6);
  opacity: 0.85;
  -webkit-mask-image: linear-gradient(180deg, #000 30%, transparent 92%);
  mask-image: linear-gradient(180deg, #000 30%, transparent 92%);
  pointer-events: none;
}
:root[data-theme='light'] .bc-cover-bg {
  filter: blur(30px) saturate(1.2);
  opacity: 0.4;
}
.bc-cover-row {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}
.bc-cover-row .m-poster {
  box-shadow: 0 10px 22px -14px rgba(0, 0, 0, 0.85);
}
.bc-cover.is-viewable:hover .bc-cover-row :deep(img) {
  transform: scale(1.045);
}
.bc-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 10px 16px 14px;
}
.bc-head {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.bc-kind {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 9px;
  color: var(--m-text-2);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
}
.bc-name {
  flex: 1;
  min-width: 0;
  font-size: var(--fs-md);
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--m-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* 已订阅：小号淡色胶囊，不再给整张卡加橙框 */
.bc-status {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 22px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--accent-text, var(--accent));
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
}
.bc-meta {
  margin-top: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.bc-err {
  margin-top: 4px;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
.bc-top {
  margin: 10px 0 0;
  padding: 8px 0 0;
  list-style: none;
  border-top: 1px solid var(--m-line);
}
.bc-top li {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 3px 0;
  font-size: var(--fs-sm);
}
.bc-top-rank {
  flex-shrink: 0;
  width: 14px;
  font-weight: 600;
  color: var(--m-text-3);
}
.bc-top-name {
  flex: 1;
  min-width: 0;
  color: var(--m-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.bc-top-unrated {
  color: var(--m-text-3);
}
/* 按钮行贴底：同一行的卡片按钮对齐 */
.bc-actions {
  margin-top: auto;
  padding-top: 12px;
  display: flex;
  align-items: center;
  gap: 6px;
}
.m-btn.m-btn.bc-douban {
  margin-left: auto;
  gap: 4px;
}
.is-spinning {
  animation: bc-spin 0.9s linear infinite;
}
@keyframes bc-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .is-spinning {
    animation: none;
  }
}
</style>
