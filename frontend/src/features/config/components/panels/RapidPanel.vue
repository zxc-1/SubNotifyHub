<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import FieldInput from '../FieldInput.vue'
import PanelHeader from '../PanelHeader.vue'
import RapidCapabilityStatus from '../RapidCapabilityStatus.vue'
import RapidSourceCredentials from '../RapidSourceCredentials.vue'
import { useRapidSources } from '@/features/rapid/useRapidSources'

const RAPID_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`
const cap = useRapidSources()
onMounted(() => void cap.load(false))
onBeforeUnmount(() => cap.dispose())
const headerStatus = computed(() => {
  if (cap.loading.value) return { tone: 'loading', text: '读取中…' }
  if (cap.unreachable.value) return { tone: 'err', text: '状态读取失败' }
  if (!cap.result.value) return { tone: 'idle', text: '未读取' }
  return { tone: 'idle', text: `${cap.configuredCount.value}/${cap.total.value} 来源已配置` }
})
</script>

<template>
  <article class="svc-panel" data-panel="rapid">
    <PanelHeader
      :icon="RAPID_ICON"
      service="rapid"
      title="Rapid 转存"
      subtitle="直接读取分享 · 115 秒传 · 普通上传"
      :show-status-pill="false"
    >
      <template #actions>
        <button
          type="button"
          class="rapid-test-btn"
          :disabled="cap.loading.value"
          @click="cap.load(true)"
        >
          {{ cap.loading.value ? '读取中…' : '刷新状态' }}
        </button>
        <span class="rapid-conn-pill" :data-tone="headerStatus.tone"
          ><span class="rapid-conn-dot" />{{ headerStatus.text }}</span
        >
      </template>
    </PanelHeader>
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head"><span class="svc-section-title">直接来源</span></div>
        <p class="rapid-source-hint">
          配置分享来源后可浏览文件与目录。目标账号请在 115 网盘配置页填写 Cookie。
        </p>
        <div class="rapid-cap-wrap">
          <RapidCapabilityStatus
            :loading="cap.loading.value"
            :result="cap.result.value"
            :unreachable="cap.unreachable.value"
            :providers="cap.providers.value"
            :configured-count="cap.configuredCount.value"
            @refresh="cap.load(true)"
          />
        </div>
        <RapidSourceCredentials :providers="cap.providers.value" @saved="cap.load(true)" />
      </section>
      <details class="svc-section">
        <summary>批量与清理</summary>
        <div class="svc-grid-3">
          <FieldInput
            id="cloud115_rapid_batch_max_concurrency"
            label="批量并发上限"
            type="number"
            :min="1"
            :max="8"
          />
          <FieldInput
            id="cloud115_rapid_temp_resource_ttl_seconds"
            label="临时资源 TTL（秒）"
            type="number"
            :min="60"
          />
          <FieldInput
            id="cloud115_rapid_cleanup_batch_size"
            label="清理批大小"
            type="number"
            :min="1"
          />
        </div>
      </details>
    </div>
  </article>
</template>

<style scoped>
/* 刷新按钮与既有状态胶囊同高。 */
.rapid-test-btn {
  display: inline-flex;
  align-items: center;
  height: 28px;
  padding: 0 14px;
  border-radius: 999px;
  font-size: var(--fs-sm, 0.85rem);
  font-weight: 500;
  color: var(--text, #d0d4dc);
  background: var(--surface-2, #1a1e27);
  border: 1px solid var(--border, #2a2f3a);
  cursor: pointer;
  white-space: nowrap;
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-test-btn:hover:not(:disabled) {
  color: var(--text-strong, #fff);
  border-color: var(--border-strong, #3a4150);
}
.rapid-test-btn:disabled {
  cursor: wait;
  opacity: 0.6;
}
.rapid-test-btn:focus-visible {
  outline: 2px solid var(--accent, #7c5cff);
  outline-offset: 2px;
}

/* 来源配置摘要复用既有 token 色板。 */
.rapid-conn-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: var(--fs-sm, 0.85rem);
  font-weight: 500;
  color: var(--muted, #8a8f98);
  background: var(--surface-2, #1a1e27);
  border: 1px solid var(--border, #2a2f3a);
  white-space: nowrap;
}
.rapid-conn-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle, #64748b);
  flex-shrink: 0;
}
.rapid-conn-pill[data-tone='ok'] {
  color: var(--state-success, #22c55e);
  border-color: color-mix(in srgb, var(--state-success, #22c55e) 32%, transparent);
}
.rapid-conn-pill[data-tone='ok'] .rapid-conn-dot {
  background: var(--state-success, #22c55e);
  box-shadow: 0 0 6px color-mix(in srgb, var(--state-success, #22c55e) 60%, transparent);
}
.rapid-conn-pill[data-tone='err'] {
  color: var(--state-error, #ef4444);
  border-color: color-mix(in srgb, var(--state-error, #ef4444) 32%, transparent);
}
.rapid-conn-pill[data-tone='err'] .rapid-conn-dot {
  background: var(--state-error, #ef4444);
}
.rapid-conn-pill[data-tone='loading'] {
  color: var(--accent, #7c5cff);
}
.rapid-conn-pill[data-tone='loading'] .rapid-conn-dot {
  background: var(--accent, #7c5cff);
  animation: rapid-conn-pulse 1.2s ease-in-out infinite;
}
@keyframes rapid-conn-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.3;
  }
}

/* 能力网格容器：浅背景 + 描边，与上方连接输入框区分层次。 */
.rapid-cap-wrap {
  margin-top: 14px;
  padding: 14px 16px;
  border-radius: 12px;
  background: color-mix(in srgb, var(--surface-2, #1a1e27) 55%, transparent);
  border: 1px solid var(--border, #2a2f3a);
}

.rapid-source-hint {
  color: var(--muted);
  font-size: var(--fs-sm);
  line-height: 1.6;
}
</style>
