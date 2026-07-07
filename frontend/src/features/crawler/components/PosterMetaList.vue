<script setup lang="ts">
// features/crawler/components/PosterMetaList.vue —— 详情右列：影片资料 + 本地状态 + 推荐候选
// 原则：单字段缺失整行不显示，不留空标签。本地字段先显示，第三方补全（Task 8）只补空不覆盖。
// number/emby 由后端 BFF 透传；rank 面板仅在有候选时出现，且不改 rank 合同。

import { computed } from 'vue'
import type { ExternalMeta, PosterDetail } from '../api'
import { formatTime } from '../utils'
import PosterSearchLinks from './PosterSearchLinks.vue'
import type { SearchProvider } from '../searchProviders'
import { sourceLabel } from '../sourceMap'

interface Props {
  detail: PosterDetail | null
  searchProviders?: SearchProvider[]
}
const props = defineProps<Props>()

const emit = defineEmits<{
  refresh: [id: PosterDetail['id']]
}>()

const numberText = computed(() => String(props.detail?.number || '').trim())
const embyIn = computed(() => Boolean(props.detail?.emby))
const ext = computed<ExternalMeta | null>(() => props.detail?.externalMeta ?? null)

// provider 展示名：javdb → JavDB
const providerLabel = computed(() => {
  const p = String(ext.value?.provider || '').trim()
  if (!p) return ''
  if (p.toLowerCase() === 'javdb') return 'JavDB'
  if (p.toLowerCase() === 'javbus') return 'JavBus'
  return p
})

// 有值才显示的资料行：本地字段 + 第三方补全（只补空，不覆盖本地已有）
const rows = computed(() => {
  const d = props.detail
  if (!d) return [] as Array<{ k: string; v: string }>
  const e = ext.value
  const out: Array<{ k: string; v: string }> = []
  if (numberText.value) out.push({ k: '番号', v: numberText.value })
  if (d.title) out.push({ k: '标题', v: String(d.title) })
  // 第三方补全字段（本地采集通常缺失）：有值才显示
  if (e?.releaseDate) out.push({ k: '发行', v: String(e.releaseDate) })
  if (e?.studio) out.push({ k: '片商', v: String(e.studio) })
  if (e?.actors?.length) out.push({ k: '演员', v: e.actors.join('、') })
  const mergedTags = d.tags?.length ? d.tags : (e?.tags ?? [])
  if (mergedTags.length) out.push({ k: '标签', v: mergedTags.join(' · ') })
  if (typeof e?.rating === 'number') out.push({ k: '评分', v: String(e.rating) })
  if (d.source) out.push({ k: '来源', v: sourceLabel(String(d.source)) })
  if (d.section) out.push({ k: '板块', v: String(d.section) })
  if (d.tid) out.push({ k: 'TID', v: String(d.tid) })
  if (d.ts) out.push({ k: '采集时间', v: formatTime(d.ts) })
  return out
})

// 第三方资料补全状态行（无 externalMeta 则不显示该行）
const hasNumber = computed(() => numberText.value.length > 0)
const extStatus = computed(() => String(ext.value?.status || '').trim())
// 番号缺失时不提供刷新入口，只提示无法补全
const canRefresh = computed(() => hasNumber.value && !!ext.value)

// P0 错误码 → 用户友好文案（不新增 status 枚举，只映射 errorMessage/lastRefreshError）。
// failed 主状态行：已知错误码给专属文案，未知码回退通用「补全失败：<码>」。
const FAILED_ERROR_TEXT: Record<string, string> = {
  rate_limited: '补全暂被限流，请稍后重试',
  failure_cooldown: '补全仍在冷却中，请稍后重试',
  external_meta_disabled: '第三方资料补全已关闭',
}
// fresh/stale 非阻塞提示行：限流/冷却给专属文案，其它已知失败回退「最近刷新失败：<码>」。
const LAST_REFRESH_HINT: Record<string, string> = {
  rate_limited: '最近刷新被限流，展示的是缓存资料',
  failure_cooldown: '最近刷新仍在冷却中，展示的是缓存资料',
}

const extStatusText = computed(() => {
  const e = ext.value
  if (!e) return ''
  if (!hasNumber.value) return '未识别番号，无法补全'
  const src = providerLabel.value || '第三方'
  switch (e.status) {
    case 'fresh':
      return `资料来源：${src}${e.fetchedAt ? ` · ${formatTime(e.fetchedAt)}` : ''}`
    case 'stale':
      return `资料来源：${src} · 已过期`
    case 'refreshing':
      return '补全中…'
    case 'failed': {
      const code = String(e.errorMessage || '').trim()
      return FAILED_ERROR_TEXT[code] ?? `补全失败：${code || '请稍后重试'}`
    }
    case 'missing':
    default:
      return '第三方资料未补全'
  }
})

// 按钮文案：missing→补全 / failed→重试 / 其它→刷新
const refreshLabel = computed(() => {
  const s = extStatus.value
  if (s === 'missing') return '补全'
  if (s === 'failed') return '重试'
  return '刷新'
})

const refreshing = computed(() => extStatus.value === 'refreshing')

// 第三方资料补全已关闭：不调用 provider，禁用按钮。
const extDisabled = computed(
  () => extStatus.value === 'failed' && String(ext.value?.errorMessage || '').trim() === 'external_meta_disabled',
)
// 按钮禁用：刷新中或补全已关闭。
const refreshDisabled = computed(() => refreshing.value || extDisabled.value)

// provider 失败但仍有旧成功资料时展示的非阻塞提示（限流/冷却给友好文案）。
const lastRefreshError = computed(() => String(ext.value?.lastRefreshError || '').trim())
const lastRefreshHint = computed(() => {
  const code = lastRefreshError.value
  if (!code) return ''
  return LAST_REFRESH_HINT[code] ?? `最近刷新失败：${code}`
})

function onRefresh(): void {
  if (props.detail && canRefresh.value && !refreshDisabled.value) emit('refresh', props.detail.id)
}

const rankCandidates = computed(() => (props.detail?.rank?.candidates ?? []).slice(0, 3))
const bestId = computed(() => String(props.detail?.rank?.bestArticleId ?? ''))

function candidateKey(c: Record<string, unknown>): string {
  return String(c.article_id ?? c.item_id ?? c.title ?? '')
}
function isBest(c: Record<string, unknown>): boolean {
  const id = String(c.article_id ?? c.item_id ?? '')
  return id !== '' && id === bestId.value
}
</script>

<template>
  <div class="poster-meta-list">
    <!-- 番号 / Emby 顶部状态 -->
    <div class="poster-meta-badges">
      <span class="poster-meta-number">{{ numberText || '番号未知' }}</span>
      <span class="poster-meta-emby" :class="{ 'is-in': embyIn }">
        {{ embyIn ? '已入 Emby' : '未入库' }}
      </span>
    </div>

    <!-- 影片资料行：有值才显示（本地 + 第三方补全并入，只补空不覆盖本地） -->
    <dl class="poster-meta-rows">
      <div v-for="row in rows" :key="row.k" class="poster-meta-row">
        <dt class="meta-k">{{ row.k }}</dt>
        <dd class="meta-v">{{ row.v }}</dd>
      </div>
    </dl>

    <!-- 第三方资料补全状态行 + 刷新动作（无 externalMeta 不渲染整块） -->
    <div v-if="ext" class="poster-meta-external" data-test="external-meta">
      <span class="poster-meta-external-line">{{ extStatusText }}</span>
      <span
        v-if="lastRefreshHint && (extStatus === 'fresh' || extStatus === 'stale')"
        class="poster-meta-external-warn"
      >
        {{ lastRefreshHint }}
      </span>
      <button
        v-if="canRefresh"
        type="button"
        class="poster-meta-external-btn"
        data-test="external-meta-refresh"
        :disabled="refreshDisabled"
        @click="onRefresh"
      >
        {{ refreshing ? '补全中…' : refreshLabel }}
      </button>
    </div>

    <!-- 外部站搜索：番号优先、缺则标题，都无则整行不渲染 -->
    <PosterSearchLinks
      :number="numberText"
      :title="String(detail?.title ?? '')"
      :providers="searchProviders"
    />

    <!-- 推荐投递候选（rank） -->
    <div v-if="rankCandidates.length" class="rank-panel">
      <div class="rank-title">推荐投递候选</div>
      <div
        v-for="c in rankCandidates"
        :key="candidateKey(c)"
        class="rank-row"
        :class="{ best: isBest(c) }"
      >
        <div class="rank-row-main">
          <span class="rank-score">{{ Math.round(Number(c.score ?? 0)) }}</span>
          <span class="rank-candidate-title">{{ c.title }}</span>
        </div>
        <div class="rank-reasons">
          {{ (Array.isArray(c.reasons) ? c.reasons : []).join(' · ') || '基础候选' }}
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.poster-meta-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.poster-meta-badges {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.poster-meta-number {
  font-family: 'SF Mono', ui-monospace, monospace;
  font-weight: 700;
  font-size: var(--fs-md);
  color: var(--text);
}
.poster-meta-emby {
  font-size: var(--fs-xs);
  font-weight: 600;
  padding: 2px 8px;
  border-radius: var(--radius-pill, 999px);
  background: rgba(255, 255, 255, 0.06);
  color: var(--muted);
}
.poster-meta-emby.is-in {
  background: rgba(34, 197, 94, 0.18);
  color: #86efac;
}
.poster-meta-rows {
  display: flex;
  flex-direction: column;
  margin: 0;
}
.poster-meta-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  border-top: 1px solid var(--border);
  font-size: var(--fs-base);
}
.meta-k {
  color: var(--muted);
}
.meta-v {
  color: var(--text);
  text-align: right;
  overflow-wrap: anywhere;
}
.rank-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md, 8px);
  background: rgba(255, 255, 255, 0.04);
}
.rank-title {
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--text);
}
.rank-row {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px;
  border-radius: var(--radius-sm, 6px);
  background: rgba(255, 255, 255, 0.03);
}
.rank-row.best {
  border: 1px solid var(--accent);
}
.rank-row-main {
  display: flex;
  align-items: center;
  gap: 8px;
}
.rank-score {
  min-width: 34px;
  text-align: center;
  font-family: 'SF Mono', ui-monospace, monospace;
  color: var(--accent-text, var(--accent));
}
.rank-candidate-title {
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rank-reasons {
  font-size: var(--fs-xs);
  color: var(--muted);
}
</style>
