<script setup lang="ts">
// features/crawler/components/PosterMetaList.vue —— 详情右列：影片资料 + 本地状态 + 推荐候选
// 原则：单字段缺失整行不显示，不留空标签。本地字段先显示，第三方补全（Task 8）只补空不覆盖。
// number/emby 由后端 BFF 透传；rank 面板仅在有候选时出现，且不改 rank 合同。

import { computed } from 'vue'
import type { ExternalMeta, PosterDetail } from '../api'
import { formatTime, primaryNumber, providerDisplayLabel, rankReasonsText } from '../utils'
import PosterSearchLinks from './PosterSearchLinks.vue'
import { safeExternalUrl, type SearchProvider } from '../searchProviders'
import { sourceLabel } from '../sourceMap'

interface Props {
  detail: PosterDetail | null
  searchProviders?: SearchProvider[]
}
const props = defineProps<Props>()

const emit = defineEmits<{
  refresh: [id: PosterDetail['id']]
}>()

// 外部站搜索用的番号：收敛为干净主番号（HMN-831,HMN-00831 → HMN-831），
// 逗号双写/过量前导零直接粘到 JavBus 等搜索框搜不出结果，故与详情眉标一致归一。
const numberText = computed(() => primaryNumber(props.detail?.number))
const embyIn = computed(() => Boolean(props.detail?.emby))
const ext = computed<ExternalMeta | null>(() => props.detail?.externalMeta ?? null)
type MetaRow = { k: string; v: string; href?: string }

// provider 展示名：javdb → JavDB（映射集中在 utils，眉标与来源行共用）
const providerLabel = computed(() => providerDisplayLabel(ext.value?.provider))
const providerHref = computed(() => safeExternalUrl(String(ext.value?.providerUrl || '').trim()))

function mergeTextList(...lists: Array<unknown[] | undefined>): string[] {
  const out: string[] = []
  for (const list of lists) {
    if (!Array.isArray(list)) continue
    for (const item of list) {
      const text = String(item || '').trim()
      if (text && !out.includes(text)) out.push(text)
    }
  }
  return out
}

// 核心数据条：评分/发行/时长/演员数——高端媒体详情页的「一眼扫重点」横条。
// 发行展示完整 releaseDate（含年月日）；演员取名字条数。任一有值才收入，全空整条不渲染。
type Stat = { label: string; value: string }
const stats = computed<Stat[]>(() => {
  const e = ext.value
  if (!e) return []
  const out: Stat[] = []
  if (e.releaseDate) out.push({ label: '发行', value: String(e.releaseDate) })
  if (e.runtime) out.push({ label: '时长', value: String(e.runtime) })
  if (e.actors?.length) out.push({ label: '演员', value: String(e.actors.length) })
  return out
})

// 评分：独立 accent 徽章（★ + 数值），比数据条格更醒目。仅数字型评分显示。
const ratingText = computed(() => {
  const r = ext.value?.rating
  return typeof r === 'number' ? String(r) : ''
})

// 标签 chip：本地 + 第三方合并去重（本地在前，第三方只补空不覆盖顺序）。
const tagChips = computed(() => mergeTextList(props.detail?.tags, ext.value?.tags))

// 演员 chip：第三方补全的演员名（本地采集通常无演员字段）；去空去空白。
const actorChips = computed(() => {
  const list = ext.value?.actors
  if (!Array.isArray(list)) return [] as string[]
  return list.map((a) => String(a || '').trim()).filter((a) => a.length > 0)
})

// 简介：独立段落展示，不再挤进 dl 行。
const summaryText = computed(() => String(ext.value?.summary || '').trim())

// 长尾资料行：导演/片商/发行商/系列/资料页——次级信息，重点已由数据条 + chip 承载。
// 发行/时长/评分归数据条，演员/标签归 chip，简介归独立段落，故不在此重复。
const rows = computed(() => {
  const d = props.detail
  if (!d) return [] as MetaRow[]
  const e = ext.value
  const out: MetaRow[] = []
  if (e?.director) out.push({ k: '导演', v: String(e.director) })
  if (e?.studio) out.push({ k: '片商', v: String(e.studio) })
  if (e?.label) out.push({ k: '发行商', v: String(e.label) })
  if (e?.series) out.push({ k: '系列', v: String(e.series) })
  if (providerHref.value) out.push({ k: '资料页', v: `${providerLabel.value || '第三方'} 详情页`, href: providerHref.value })
  return out
})

// 本地采集状态行：Emby / 来源 / 板块 / 采集时间 / TID（有值才拼），弱化于影片元数据，
// 与影片元数据分层（spec:578）。番号已归顶部身份区，不在此重复。
const localStatusParts = computed(() => {
  const d = props.detail
  if (!d) return [] as string[]
  const parts: string[] = []
  if (d.source) parts.push(sourceLabel(String(d.source)))
  if (d.section) parts.push(String(d.section))
  if (d.ts) parts.push(formatTime(d.ts))
  if (d.tid) parts.push(`TID ${d.tid}`)
  return parts
})

// 第三方资料补全状态行（无 externalMeta 则不显示该行）
const hasNumber = computed(() => numberText.value.length > 0)
const extStatus = computed(() => String(ext.value?.status || '').trim())
// 番号缺失时不提供刷新入口，只提示无法补全
const canRefresh = computed(() => hasNumber.value && !!ext.value)
const isAutoRefreshing = computed(() => {
  return extStatus.value === 'refreshing' && String(ext.value?.refreshSource ?? '') === 'auto'
})

// P0 错误码 → 用户友好文案（不新增 status 枚举，只映射 errorMessage/lastRefreshError）。
// failed 主状态行：已知错误码给专属文案，未知码回退通用「补全失败：<码>」。
const FAILED_ERROR_TEXT: Record<string, string> = {
  rate_limited: '补全暂被限流，请稍后重试',
  failure_cooldown: '补全仍在冷却中，请稍后重试',
  external_meta_disabled: '第三方资料补全已关闭',
  provider_blocked: '第三方站点暂时拦截，已尝试其它来源',
  not_found: '第三方资料未找到，请稍后重试',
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
      return isAutoRefreshing.value ? '正在自动补全第三方资料…' : '正在刷新第三方资料…'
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

const selfId = computed(() => String(props.detail?.id ?? ''))
const selfTitle = computed(() => String(props.detail?.title ?? '').trim())
// rank 是"同番号其它候选"的弱提示（spec:631）：排除当前影片自身；再排除与当前影片
// 同标题的重复采集候选（同番号库里常有一条重复文章，展示出来只是同一部片，像投递面板）。
// 过滤后为空则整块不渲染，避免把详情页变成投递面板。
const rankCandidates = computed(() => {
  const all = props.detail?.rank?.candidates ?? []
  return all
    .filter((c) => {
      const rec = c as Record<string, unknown>
      const id = String(rec.article_id ?? rec.item_id ?? '')
      if (id !== '' && id === selfId.value) return false
      const title = String(rec.title ?? '').trim()
      if (title !== '' && title === selfTitle.value) return false
      return true
    })
    .slice(0, 3)
})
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
    <!-- 评分独立 accent 徽章 + 核心数据条（发行/时长/演员数），一眼扫重点。
         两者任一有值即渲染外层，都无则整块不显示。 -->
    <div v-if="ratingText || stats.length" class="poster-highlight-row">
      <div v-if="ratingText" class="poster-rating-badge" data-test="poster-rating-badge">
        <span class="poster-rating-star" aria-hidden="true">★</span>
        <span class="poster-rating-value">{{ ratingText }}</span>
      </div>
      <div v-if="stats.length" class="poster-stat-band" data-test="poster-stat-band">
        <div v-for="stat in stats" :key="stat.label" class="poster-stat">
          <div class="poster-stat-value">{{ stat.value }}</div>
          <div class="poster-stat-label">{{ stat.label }}</div>
        </div>
      </div>
    </div>

    <!-- 简介：独立段落（第三方补全，有才显示） -->
    <p v-if="summaryText" class="poster-summary">{{ summaryText }}</p>

    <!-- 演员 chip：cast 高价值信息，accent 淡底强调 -->
    <div v-if="actorChips.length" class="poster-chip-group poster-actors">
      <span class="poster-chip-label">演员</span>
      <span v-for="a in actorChips" :key="a" class="poster-actor-chip">{{ a }}</span>
    </div>

    <!-- 标签 chip：本地 + 第三方合并去重，中性底 -->
    <div v-if="tagChips.length" class="poster-chip-group poster-tags">
      <span class="poster-chip-label">标签</span>
      <span v-for="t in tagChips" :key="t" class="poster-tag-chip">{{ t }}</span>
    </div>

    <!-- 长尾资料行：导演/片商/发行商/系列/资料页（有值才显示）。番号归顶部身份区。 -->
    <dl class="poster-meta-rows">
      <div v-for="row in rows" :key="row.k" class="poster-meta-row">
        <dt class="meta-k">{{ row.k }}</dt>
        <dd class="meta-v">
          <a
            v-if="row.href"
            class="meta-link"
            :href="row.href"
            target="_blank"
            rel="noopener noreferrer"
          >
            {{ row.v }}
          </a>
          <template v-else>{{ row.v }}</template>
        </dd>
      </div>
    </dl>

    <!-- 本地采集状态行：Emby 徽章（唯一展示处）+ 来源/板块/采集时间/TID，弱化于影片元数据 -->
    <div class="poster-local-status" data-test="poster-local-status">
      <span class="poster-meta-emby" :class="{ 'is-in': embyIn }">
        {{ embyIn ? '已入 Emby' : '未入库' }}
      </span>
      <span v-if="localStatusParts.length" class="poster-local-status-text">
        {{ localStatusParts.join(' · ') }}
      </span>
    </div>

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

    <!-- 同番号其它候选（rank 弱提示，spec:631）：排除自身后有候选才展示 -->
    <div v-if="rankCandidates.length" class="rank-panel">
      <div class="rank-title">同番号其它候选</div>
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
          {{ rankReasonsText(Array.isArray(c.reasons) ? (c.reasons as string[]) : undefined) }}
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
/* 评分徽章 + 数据条同行：评分抢眼(accent 实底)，数据条占剩余宽 */
.poster-highlight-row {
  display: flex;
  align-items: stretch;
  gap: 10px;
  flex-wrap: wrap;
}
/* 评分 accent 徽章：★ + 大数值，实底强调，详情页最抢眼的单点信息 */
.poster-rating-badge {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  min-width: 66px;
  padding: 8px 14px;
  border-radius: var(--radius-md);
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: var(--text-on-accent);
  box-shadow: 0 6px 18px var(--accent-glow);
}
.poster-rating-star {
  font-size: 13px;
  line-height: 1;
}
.poster-rating-value {
  font-size: 20px;
  font-weight: 800;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
/* 核心数据条：等分格 + 竖分隔线，大数字 + 小标签 */
.poster-stat-band {
  flex: 1 1 auto;
  display: flex;
  flex-wrap: wrap;
  padding: 12px 2px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.055), rgba(255, 255, 255, 0.02));
}
.poster-stat {
  flex: 1 1 auto;
  min-width: 68px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 2px 14px;
  text-align: center;
  border-left: 1px solid var(--divider);
}
.poster-stat:first-child {
  border-left: none;
}
.poster-stat-value {
  font-size: 16px;
  font-weight: 700;
  line-height: 1.15;
  color: var(--text-strong);
  font-variant-numeric: tabular-nums;
}
.poster-stat-label {
  font-size: var(--fs-xs);
  color: var(--muted);
  letter-spacing: 0.04em;
}
/* 简介：独立段落，弱化正文色 */
.poster-summary {
  margin: 0;
  font-size: var(--fs-md);
  line-height: 1.6;
  color: var(--text-muted);
  overflow-wrap: anywhere;
}
/* 演员 / 标签 chip 组 */
.poster-chip-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.poster-chip-label {
  font-size: var(--fs-xs);
  color: var(--muted);
  margin-right: 2px;
}
.poster-actor-chip,
.poster-tag-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 1.5;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.04);
  color: var(--text);
}
/* 演员 chip：accent 淡底强调（cast 是详情页高价值信息） */
.poster-actor-chip {
  border-color: var(--accent-ring);
  background: var(--accent-soft);
  color: var(--accent-text);
}
.poster-local-status {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.poster-local-status-text {
  overflow-wrap: anywhere;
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
  display: grid;
  grid-template-columns: max-content 1fr;
  column-gap: 20px;
  row-gap: 2px;
  margin: 0;
}
.poster-meta-row {
  display: grid;
  grid-template-columns: subgrid;
  grid-column: 1 / -1;
  align-items: baseline;
  padding: 9px 0;
  border-top: 1px solid var(--border);
  font-size: 14px;
  line-height: 1.5;
}
.poster-meta-row:first-child {
  border-top: none;
}
.meta-k {
  color: var(--muted);
  font-size: 12px;
  letter-spacing: 0.02em;
  white-space: nowrap;
}
.meta-v {
  color: var(--text);
  overflow-wrap: anywhere;
}
.meta-link {
  color: var(--accent);
  text-decoration: none;
}
.meta-link:hover {
  text-decoration: underline;
}
.poster-meta-external {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md, 8px);
  background: rgba(255, 255, 255, 0.03);
  font-size: var(--fs-sm);
}
.poster-meta-external-line {
  flex: 1;
  min-width: 0;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.poster-meta-external-warn {
  flex-basis: 100%;
  color: var(--warn, #fbbf24);
  font-size: var(--fs-xs);
}
.poster-meta-external-btn {
  flex-shrink: 0;
  padding: 4px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-pill, 999px);
  background: rgba(255, 255, 255, 0.06);
  color: var(--text);
  font-size: var(--fs-xs);
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}
.poster-meta-external-btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.12);
}
.poster-meta-external-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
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
