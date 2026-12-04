<script setup lang="ts">
// features/crawler/components/PosterDetailFooter.vue —— 详情出处与状态
// 入库状态（唯一展示处）· 来源 · 板块 · 采集时间 · TID · 第三方资料来源 / 补全状态 + 刷新。
// 默认一行弱化页脚；stacked 时竖排（详情右侧操作面板用）：入库状态做成徽标，其余一行一条。
// 补全状态矩阵（fresh/stale/missing/failed/refreshing 五态 + 错误码友好文案）沿用旧 PosterMetaList，只是挪到页脚。

import { computed } from 'vue'
import type { ExternalMeta, PosterDetail } from '../api'
import { formatTime, primaryNumber, providerDisplayLabel } from '../utils'
import { sourceLabel } from '../sourceMap'

const props = defineProps<{ detail: PosterDetail | null; stacked?: boolean }>()
const emit = defineEmits<{ refresh: [id: PosterDetail['id']] }>()

const ext = computed<ExternalMeta | null>(() => props.detail?.externalMeta ?? null)
const hasNumber = computed(() => primaryNumber(props.detail?.number).length > 0)
const embyIn = computed(() => Boolean(props.detail?.emby))

// 无番号时板块已经在 hero 眉标显示，页脚不再重复。
const localParts = computed<string[]>(() => {
  const d = props.detail
  if (!d) return []
  const parts: string[] = []
  if (d.source) parts.push(sourceLabel(String(d.source)))
  if (d.section && hasNumber.value) parts.push(String(d.section))
  if (d.ts) parts.push(`采集于 ${formatTime(d.ts)}`)
  if (d.tid) parts.push(`TID ${d.tid}`)
  return parts
})

// 错误码 → 友好文案（不新增 status 枚举，只映射 errorMessage / lastRefreshError）。
const FAILED_ERROR_TEXT: Record<string, string> = {
  rate_limited: '补全暂被限流，请稍后重试',
  failure_cooldown: '补全仍在冷却中，请稍后重试',
  external_meta_disabled: '第三方资料补全已关闭',
  provider_blocked: '第三方站点暂时拦截，已尝试其它来源',
  not_found: '第三方资料未找到，请稍后重试',
}
const LAST_REFRESH_HINT: Record<string, string> = {
  rate_limited: '最近刷新被限流，展示的是缓存资料',
  failure_cooldown: '最近刷新仍在冷却中，展示的是缓存资料',
}

const status = computed(() => String(ext.value?.status || '').trim())
const providerLabel = computed(() => providerDisplayLabel(ext.value?.provider))
const isAuto = computed(() => status.value === 'refreshing' && String(ext.value?.refreshSource ?? '') === 'auto')

const extText = computed(() => {
  const e = ext.value
  if (!e) return ''
  if (!hasNumber.value) return '未识别番号，无法补全第三方资料'
  const src = providerLabel.value || '第三方'
  switch (e.status) {
    case 'fresh':
      return `资料来源：${src}${e.fetchedAt ? ` · ${formatTime(e.fetchedAt)}` : ''}`
    case 'stale':
      return `资料来源：${src} · 已过期`
    case 'refreshing':
      return isAuto.value ? '正在自动补全第三方资料…' : '正在刷新第三方资料…'
    case 'failed': {
      const code = String(e.errorMessage || '').trim()
      return FAILED_ERROR_TEXT[code] ?? `补全失败：${code || '请稍后重试'}`
    }
    default:
      return '第三方资料未补全'
  }
})
const extIsWarn = computed(() => status.value === 'failed')

const lastHint = computed(() => {
  const code = String(ext.value?.lastRefreshError || '').trim()
  if (!code || (status.value !== 'fresh' && status.value !== 'stale')) return ''
  return LAST_REFRESH_HINT[code] ?? `最近刷新失败：${code}`
})

const canRefresh = computed(() => hasNumber.value && !!ext.value)
const refreshing = computed(() => status.value === 'refreshing')
const disabledByConfig = computed(
  () => status.value === 'failed' && String(ext.value?.errorMessage || '').trim() === 'external_meta_disabled',
)
const refreshLabel = computed(() => {
  if (refreshing.value) return '补全中…'
  if (status.value === 'missing') return '补全'
  if (status.value === 'failed') return '重试'
  return '刷新'
})

function onRefresh(): void {
  if (props.detail && canRefresh.value && !refreshing.value && !disabledByConfig.value) emit('refresh', props.detail.id)
}
</script>

<template>
  <footer class="poster-foot" :class="{ 'is-stacked': stacked }">
    <span class="poster-foot-status" data-test="poster-local-status">
      <span class="poster-foot-lib" :class="{ 'is-in': embyIn }"><i aria-hidden="true"></i>{{ embyIn ? '已入 Emby' : '未入库' }}</span>
      <span v-for="p in localParts" :key="p" class="poster-foot-part">{{ p }}</span>
    </span>
    <span v-if="ext" class="poster-foot-ext" data-test="external-meta">
      <span class="poster-foot-part" :class="{ 'is-warn': extIsWarn }">{{ extText }}</span>
      <span v-if="lastHint" class="poster-foot-part is-warn">{{ lastHint }}</span>
    </span>
    <button
      v-if="canRefresh"
      type="button"
      class="poster-foot-act"
      data-test="external-meta-refresh"
      :disabled="refreshing || disabledByConfig"
      @click="onRefresh"
    >
      {{ refreshLabel }}
    </button>
  </footer>
</template>

<style scoped>
.poster-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 0;
  padding: 16px 0 4px;
  border-top: 1px solid var(--divider);
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.poster-foot-status,
.poster-foot-ext {
  display: contents;
}
/* 各段之间用「·」隔开；首段（入库状态）前不加 */
.poster-foot-part::before {
  content: '·';
  margin: 0 9px;
  color: var(--text-faint);
}
.poster-foot-part {
  overflow-wrap: anywhere;
}
.poster-foot-part.is-warn {
  color: var(--state-warning);
}
.poster-foot-lib {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
}
.poster-foot-lib i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-faint);
}
.poster-foot-lib.is-in i {
  background: var(--state-success);
}
.poster-foot-act {
  margin-left: auto;
  padding: 4px 10px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.poster-foot-act:hover:not(:disabled) {
  color: var(--text);
  background: var(--surface-2);
}
.poster-foot-act:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
/* 竖排：入库状态是带光点的徽标，出处一行一条，刷新跟在最后 */
.poster-foot.is-stacked {
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 0;
  border-top: 0;
}
.is-stacked .poster-foot-part::before {
  content: none;
}
.is-stacked .poster-foot-lib {
  height: 26px;
  margin-bottom: 4px;
  padding: 0 11px 0 9px;
  border-radius: var(--radius-pill);
  font-weight: 600;
  color: var(--text);
  background: var(--surface-2);
}
.is-stacked .poster-foot-lib.is-in {
  background: color-mix(in srgb, var(--state-success) 14%, transparent);
}
.is-stacked .poster-foot-lib.is-in i {
  box-shadow: 0 0 10px 1px color-mix(in srgb, var(--state-success) 70%, transparent);
}
.is-stacked .poster-foot-act {
  margin: 4px 0 0;
  padding: 5px 12px;
  background: var(--surface-2);
}
.is-stacked .poster-foot-act:hover:not(:disabled) {
  background: var(--surface-3);
}
</style>
