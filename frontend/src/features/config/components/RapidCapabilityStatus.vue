<script setup lang="ts">
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import type { RapidSourceCapabilities, RapidProviderCapability } from '@/features/rapid/types'
import { providerLabel } from '@/features/rapid/utils'

const props = defineProps<{
  loading: boolean
  result: RapidSourceCapabilities | null
  unreachable: boolean
  providers: RapidProviderCapability[]
  configuredCount: number
}>()
const emit = defineEmits<{ refresh: [] }>()
const rows = computed(() => props.providers)
function statusText(item: RapidProviderCapability): string {
  if (item.configured) return '已配置 · 待验证'
  return item.provider_id === 'pan123' ? '可匿名读取' : '未配置'
}
</script>

<template>
  <div class="rapid-capability-status" aria-live="polite">
    <div class="rapid-capability-head">
      <span class="rapid-capability-title">来源状态</span>
      <span v-if="rows.length && !unreachable" class="rapid-capability-count"
        >{{ configuredCount }}/{{ rows.length }} 已配置</span
      >
      <span class="rapid-capability-spacer" />
      <button
        class="rapid-capability-refresh"
        type="button"
        title="刷新来源状态"
        aria-label="刷新来源状态"
        :disabled="loading"
        @click="emit('refresh')"
      >
        <Icon name="refresh" :size="16" :class="{ spinning: loading }" />
      </button>
    </div>
    <div v-if="loading && !result" class="rapid-capability-note">读取中…</div>
    <div v-else-if="unreachable" class="rapid-capability-note is-error">
      来源状态读取失败 · 请重试
    </div>
    <div v-else class="rapid-capability-grid">
      <div
        v-for="item in rows"
        :key="item.provider_id"
        class="rapid-cap-chip"
        :data-tone="item.configured ? 'warn' : 'idle'"
      >
        <span class="rapid-cap-dot" />
        <span class="rapid-cap-name">{{ providerLabel(item.provider) }}</span>
        <span class="rapid-cap-badge">{{ statusText(item) }}</span>
      </div>
    </div>
    <p v-if="rows.length && !unreachable" class="rapid-capability-foot">
      已配置表示凭据已保存；实际读取能力会在浏览分享时验证。123云盘支持匿名读取分享。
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
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 220px), 1fr));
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

/* 既有状态 token */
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

/* 来源状态说明 */
.rapid-capability-foot {
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--faint, #9699a6);
}
</style>
