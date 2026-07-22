<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { AbortError } from '@/api/errors'
import { useRapidApi } from '@/features/rapid/api'
import type {
  RapidOpenListCapabilities,
  RapidProviderCapabilityStatus,
} from '@/features/rapid/types'

const api = useRapidApi()
const loading = ref(false)
const result = ref<RapidOpenListCapabilities | null>(null)
const unreachable = ref(false)
let controller: AbortController | null = null

const rows = computed(() => result.value?.providers ?? [])

function statusText(status: RapidProviderCapabilityStatus): string {
  return {
    ready: '可用',
    not_configured: '未配置',
    unsupported: '不支持',
    legacy: '首次任务时验证',
  }[status]
}

// hover 提示：后端 message 如实透出三类原因（账号型「去 OpenList 添加账号」、
// 分享驱动型「无需额外账号」、不支持型「此版无分享驱动」）；无 message 时按状态兜底。
const STATUS_HINT: Record<RapidProviderCapabilityStatus, string> = {
  ready: '可秒传：OpenList 已能读取该网盘的分享。',
  not_configured: '未配置：请按提示在 OpenList 后台补齐该网盘账号或分享驱动，再点刷新。',
  unsupported: '不支持：此版 OpenList 无对应分享驱动，配账号也无法秒传该网盘分享。',
  legacy: '待验证：当前 OpenList 版本无能力接口，会在首次任务时按需验证。',
}

function chipHint(item: { status: RapidProviderCapabilityStatus; message: string | null }): string {
  return item.message?.trim() || STATUS_HINT[item.status]
}

async function load(refresh: boolean): Promise<void> {
  controller?.abort()
  const requestController = new AbortController()
  controller = requestController
  loading.value = true
  unreachable.value = false
  try {
    const nextResult = await api.capabilities.get(refresh, requestController.signal)
    if (controller === requestController) {
      result.value = nextResult
    }
  } catch (error) {
    if (controller === requestController && !(error instanceof AbortError)) {
      result.value = null
      unreachable.value = true
    }
  } finally {
    if (controller === requestController) {
      controller = null
      loading.value = false
    }
  }
}

onMounted(() => void load(false))
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <div class="rapid-capability-status" aria-live="polite">
    <div class="rapid-capability-head">
      <span class="rapid-capability-title">OpenList 能力</span>
      <button
        class="rapid-capability-refresh"
        type="button"
        title="刷新 OpenList 能力"
        aria-label="刷新 OpenList 能力"
        :disabled="loading"
        @click="load(true)"
      >
        <Icon name="refresh" :size="16" />
      </button>
    </div>

    <div v-if="loading && !result" class="rapid-capability-row">
      <span>能力状态</span><span>检测中…</span>
    </div>
    <div v-else-if="unreachable" class="rapid-capability-row is-error">
      <span>能力状态</span><span>检测失败</span>
    </div>
    <div v-else-if="result?.mode === 'legacy_create_probe'" class="rapid-capability-row">
      <span>动态来源</span><span>首次任务时验证</span>
    </div>
    <div v-else class="rapid-capability-rows">
      <div v-for="item in rows" :key="item.provider" class="rapid-capability-row" :title="chipHint(item)">
        <span>{{ item.label }}</span>
        <span :data-status="item.status">{{ statusText(item.status) }}</span>
      </div>
    </div>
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
  justify-content: space-between;
  min-height: 32px;
  gap: 12px;
}

.rapid-capability-title {
  font-size: 13px;
  font-weight: 600;
}

.rapid-capability-refresh {
  display: inline-grid;
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  place-items: center;
  border: 0;
  background: transparent;
  color: var(--text-muted, #6b7280);
  cursor: pointer;
}

.rapid-capability-refresh:hover:not(:disabled) {
  color: var(--text-primary, #111827);
  background: var(--surface-hover, rgb(127 127 127 / 8%));
}

.rapid-capability-refresh:focus-visible {
  outline: 2px solid var(--accent, #4f46e5);
  outline-offset: 2px;
}

.rapid-capability-refresh:disabled {
  cursor: wait;
  opacity: 0.55;
}

.rapid-capability-rows {
  min-width: 0;
}

.rapid-capability-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px;
  align-items: start;
  min-width: 0;
  padding: 7px 0;
  border-top: 1px solid var(--border-subtle, rgb(127 127 127 / 16%));
  font-size: 13px;
}

.rapid-capability-row > span {
  min-width: 0;
  overflow-wrap: anywhere;
}

.rapid-capability-row > span:last-child {
  text-align: right;
  color: var(--text-muted, #6b7280);
}

.rapid-capability-row [data-status='ready'] {
  color: var(--success, #15803d);
}

.rapid-capability-row.is-error > span:last-child {
  color: var(--danger, #b91c1c);
}
</style>
