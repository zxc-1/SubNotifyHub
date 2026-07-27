<script setup lang="ts">
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import type {
  RapidOpenListCapabilities,
  RapidProviderCapability,
  RapidProviderCapabilityStatus,
} from '@/features/rapid/types'
import { providerLabel } from '@/features/rapid/utils'

// 探测状态由父组件（RapidPanel）通过 useOpenListCapability 提供，header 与本网格共用同一份，
// 避免各请求一次。本组件只负责渲染网格 + 触发刷新。
const props = defineProps<{
  loading: boolean
  result: RapidOpenListCapabilities | null
  unreachable: boolean
  providers: RapidProviderCapability[]
  readyCount: number
}>()
const emit = defineEmits<{ refresh: [] }>()

const rows = computed(() => props.providers)

function statusText(status: RapidProviderCapabilityStatus): string {
  return {
    ready: '可用',
    not_configured: '未配置',
    unsupported: '不支持',
    legacy: '首次任务时验证',
  }[status]
}

// 状态 → 视觉基调：ready 绿、not_configured 静默、unsupported 红、legacy 黄。
function statusTone(status: RapidProviderCapabilityStatus): string {
  return {
    ready: 'ok',
    not_configured: 'idle',
    unsupported: 'err',
    legacy: 'warn',
  }[status]
}

// hover 提示：后端 message 如实透出三类原因（账号型「去 OpenList 添加账号」、
// 分享驱动型「无需额外账号」、不支持型「此版无分享驱动」）；无 message 时按状态兜底。
const STATUS_HINT: Record<RapidProviderCapabilityStatus, string> = {
  ready: '可秒传：PowerList 已能读取该网盘的分享。',
  not_configured: '未配置：请按提示在 PowerList 后台补齐该网盘账号或分享驱动，再点刷新。',
  unsupported: '不支持：此版 PowerList 无对应分享驱动，配账号也无法秒传该网盘分享。',
  legacy: '待验证：当前 PowerList 版本无能力接口，会在首次任务时按需验证。',
}

function chipHint(item: { status: RapidProviderCapabilityStatus; message: string | null }): string {
  return item.message?.trim() || STATUS_HINT[item.status]
}
</script>

<template>
  <div class="rapid-capability-status" aria-live="polite">
    <div class="rapid-capability-head">
      <span class="rapid-capability-title">PowerList 能力</span>
      <span
        v-if="rows.length && !loading && !unreachable && result?.mode !== 'legacy_create_probe'"
        class="rapid-capability-count"
        >{{ readyCount }}/{{ rows.length }} 可用</span
      >
      <span class="rapid-capability-spacer" />
      <button
        class="rapid-capability-refresh"
        type="button"
        title="刷新 PowerList 能力"
        aria-label="刷新 PowerList 能力"
        :disabled="loading"
        @click="emit('refresh')"
      >
        <Icon name="refresh" :size="16" :class="{ spinning: loading }" />
      </button>
    </div>

    <div v-if="loading && !result" class="rapid-capability-note">检测中…</div>
    <div v-else-if="unreachable" class="rapid-capability-note is-error">
      连接失败 · 检查 Base URL 与 Token 后重试
    </div>
    <div v-else-if="result?.mode === 'legacy_create_probe'" class="rapid-capability-note">
      能力将在首次任务时按需验证
    </div>
    <div v-else class="rapid-capability-grid">
      <div
        v-for="item in rows"
        :key="item.provider"
        class="rapid-cap-chip"
        :data-tone="statusTone(item.status)"
        :title="chipHint(item)"
      >
        <span class="rapid-cap-dot" />
        <span class="rapid-cap-name">{{ providerLabel(item.provider) }}</span>
        <span class="rapid-cap-badge">{{ statusText(item.status) }}</span>
      </div>
    </div>

    <p
      v-if="rows.length && !loading && !unreachable && result?.mode !== 'legacy_create_probe'"
      class="rapid-capability-foot"
    >
      「可用」表示 PowerList 已能读取该网盘分享；「未配置」需在 PowerList
      后台补齐该网盘账号或分享驱动后点刷新。
    </p>
  </div>
</template>

<style scoped>
.rapid-capability-status {
  margin-top: 12px;
  min-width: 0;
}

.rapid-capability-head {
  display: flex;
  align-items: center;
  min-height: 32px;
  gap: 10px;
  margin-bottom: 10px;
}

.rapid-capability-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-strong, #fff);
}

.rapid-capability-count {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
  padding: 2px 8px;
  border-radius: 999px;
  color: var(--state-success, #22c55e);
  background: color-mix(in srgb, var(--state-success, #22c55e) 14%, transparent);
}

.rapid-capability-spacer {
  flex: 1 1 auto;
}

.rapid-capability-refresh {
  display: inline-grid;
  width: 30px;
  height: 30px;
  flex: 0 0 30px;
  place-items: center;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--muted, #8a8f98);
  cursor: pointer;
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}

.rapid-capability-refresh:hover:not(:disabled) {
  color: var(--text, #d0d4dc);
  background: var(--surface-2, rgb(127 127 127 / 8%));
}

.rapid-capability-refresh:focus-visible {
  outline: 2px solid var(--accent, #4f46e5);
  outline-offset: 2px;
}

.rapid-capability-refresh:disabled {
  cursor: wait;
}

.rapid-capability-refresh :deep(svg.spinning) {
  animation: rapid-cap-spin 0.8s linear infinite;
}

@keyframes rapid-cap-spin {
  to {
    transform: rotate(360deg);
  }
}

.rapid-capability-note {
  font-size: 12px;
  color: var(--faint, #9699a6);
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--surface-2, rgb(127 127 127 / 6%));
  border: 1px dashed var(--border, #2a2f3a);
}

.rapid-capability-note.is-error {
  color: var(--state-error, #ef4444);
  border-color: color-mix(in srgb, var(--state-error, #ef4444) 40%, transparent);
  border-style: solid;
  background: color-mix(in srgb, var(--state-error, #ef4444) 8%, transparent);
}

/* 能力网格：每个网盘一枚 chip，色点 + 名称 + 状态徽章，2~4 列自适应。 */
.rapid-capability-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 8px;
  min-width: 0;
}

.rapid-cap-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--surface-2, #1a1e27);
  border: 1px solid var(--border, #2a2f3a);
  transition: border-color var(--motion-fast, 0.15s) var(--easing, ease);
}

.rapid-cap-dot {
  flex: 0 0 7px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle, #64748b);
}

.rapid-cap-name {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #d0d4dc);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rapid-cap-badge {
  flex: 0 0 auto;
  font-size: 11px;
  font-weight: 600;
  padding: 1px 7px;
  border-radius: 999px;
  color: var(--faint, #9699a6);
  background: color-mix(in srgb, var(--state-idle, #64748b) 16%, transparent);
}

/* ready：绿点、绿描边、绿徽章 */
.rapid-cap-chip[data-tone='ok'] {
  border-color: color-mix(in srgb, var(--state-success, #22c55e) 45%, var(--border, #2a2f3a));
}
.rapid-cap-chip[data-tone='ok'] .rapid-cap-dot {
  background: var(--state-success, #22c55e);
  box-shadow: 0 0 6px color-mix(in srgb, var(--state-success, #22c55e) 60%, transparent);
}
.rapid-cap-chip[data-tone='ok'] .rapid-cap-badge {
  color: var(--state-success, #22c55e);
  background: color-mix(in srgb, var(--state-success, #22c55e) 15%, transparent);
}

/* warn（待验证）：黄 */
.rapid-cap-chip[data-tone='warn'] .rapid-cap-dot {
  background: var(--state-warning, #f59e0b);
}
.rapid-cap-chip[data-tone='warn'] .rapid-cap-badge {
  color: var(--state-warning, #f59e0b);
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 15%, transparent);
}

/* err（不支持）：红 */
.rapid-cap-chip[data-tone='err'] .rapid-cap-dot {
  background: var(--state-error, #ef4444);
}
.rapid-cap-chip[data-tone='err'] .rapid-cap-badge {
  color: var(--state-error, #ef4444);
  background: color-mix(in srgb, var(--state-error, #ef4444) 15%, transparent);
}

/* 常驻脚注：澄清「可用/未配置」两类状态与后续动作，避免误当作账号无关。 */
.rapid-capability-foot {
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--faint, #9699a6);
}
</style>
