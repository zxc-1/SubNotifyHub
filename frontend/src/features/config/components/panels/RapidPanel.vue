<script setup lang="ts">
// features/config/components/panels/RapidPanel.vue —— OpenList 统一入库 115
// 字段 group 仍属 cloud115（见 fieldRegistry），仅在 rail 上与 115 网盘平级独立成页。
// 任务监控/重试界面在 features/rapid/RapidTasksPage.vue（路由 /admin/rapid），此处只管配置。

import { computed, onBeforeUnmount, onMounted } from 'vue'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import PanelHeader from '../PanelHeader.vue'
import RapidCapabilityStatus from '../RapidCapabilityStatus.vue'
import { useConfigStore } from '../../store'
import { useOpenListCapability } from '@/features/rapid/useOpenListCapability'

const RAPID_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`

// Base URL 左侧链接图标（内层 path，外层 svg 由 FieldInput 统一渲染）。
const LINK_ICON = '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'

const store = useConfigStore()

// OpenList 能力探测：header 状态摘要与 body 能力网格共用同一份（组合式函数管理竞态）。
const cap = useOpenListCapability()
onMounted(() => void cap.load(false))
onBeforeUnmount(() => cap.dispose())

// 保存前「测试连接」：用表单里正在编辑的 Base URL/Token 探测（而非运行时固化配置），
// 结果回填能力网格。Token 若仍是脱敏占位（含 *）后端会回退已保存真值。
function testConnection(): void {
  const base_url = String(store.current.cloud115_rapid_openlist_base_url ?? '').trim()
  const token = String(store.current.cloud115_rapid_openlist_token ?? '').trim()
  void cap.probe({ base_url, token })
}

// header 状态摘要：以能力探测结果为真实连接信号，取代永远停在「未测试」的假 pill。
// tone 复用 status-pill 的色板（ok/err/warn/idle），文案随探测状态实时变化。
const headerStatus = computed<{ tone: string; text: string }>(() => {
  if (cap.loading.value && !cap.result.value) return { tone: 'loading', text: '检测中…' }
  if (cap.unreachable.value) return { tone: 'err', text: '连接失败' }
  if (!cap.result.value) return { tone: 'idle', text: '未连接' }
  if (cap.isLegacy.value) return { tone: 'ok', text: '已连接 · 按需验证' }
  return { tone: 'ok', text: `已连接 · ${cap.readyCount.value}/${cap.total.value} 网盘可用` }
})

// 非 https 的 Base URL：Token 会以明文走网络，给一条轻提示（不拦截，只提醒）。
const isInsecureBaseUrl = computed<boolean>(() => {
  const raw = String(store.current.cloud115_rapid_openlist_base_url ?? '').trim()
  return /^http:\/\//i.test(raw) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(raw)
})

</script>

<template>
  <article class="svc-panel" data-panel="rapid">
    <PanelHeader
      :icon="RAPID_ICON"
      service="rapid"
      title="Rapid 转存"
      subtitle="PowerList 入库 115 · 秒传加速 · 传输兜底"
      :show-status-pill="false"
    >
      <template #actions>
        <!-- 保存前测试连接：用表单当前值探测，回填能力网格。 -->
        <button
          type="button"
          class="rapid-test-btn"
          :disabled="cap.loading.value"
          @click="testConnection"
        >
          {{ cap.loading.value ? '检测中…' : '测试连接' }}
        </button>
        <!-- 真实连接状态摘要：取代永远停在「未测试」、点不动的假胶囊。 -->
        <span class="rapid-conn-pill" :data-tone="headerStatus.tone">
          <span class="rapid-conn-dot" />
          {{ headerStatus.text }}
        </span>
      </template>
    </PanelHeader>
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">PowerList（OpenList v4 兼容）</span>
        </div>
        <div class="svc-grid-2">
          <FieldInput
            id="cloud115_rapid_openlist_base_url"
            label="PowerList Base URL"
            type="url"
            placeholder="https://powerlist.example.test"
            :icon="LINK_ICON"
          />
          <FieldSecret
            id="cloud115_rapid_openlist_token"
            label="PowerList Token"
            placeholder="PowerList API Token"
            hint="敏感字段，只写入请求体，不在页面 diff 中明文展示"
          />
        </div>
        <p v-if="isInsecureBaseUrl" class="rapid-insecure-hint">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          Base URL 是明文 http，Token 将不加密传输。仅本机/内网可接受，公网请改用 https。
        </p>
        <div class="rapid-cap-wrap">
          <RapidCapabilityStatus
            :loading="cap.loading.value"
            :result="cap.result.value"
            :unreachable="cap.unreachable.value"
            :providers="cap.providers.value"
            :ready-count="cap.readyCount.value"
            @refresh="cap.load(true)"
          />
        </div>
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
/* 保存前测试连接按钮：与状态胶囊同高，低调描边，hover 提亮。 */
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

/* header 真实连接状态摘要：色点 + 文案，随能力探测实时变化，取代永远灰着的假 pill。 */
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

/* 非 https 提示：低调的警告条，图标 + 文案。 */
.rapid-insecure-hint {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 12px;
  padding: 9px 12px;
  border-radius: 10px;
  font-size: var(--fs-sm, 0.85rem);
  line-height: 1.5;
  color: var(--state-warning, #f59e0b);
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 9%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-warning, #f59e0b) 32%, transparent);
}
.rapid-insecure-hint svg {
  flex: 0 0 auto;
  margin-top: 2px;
}
</style>
