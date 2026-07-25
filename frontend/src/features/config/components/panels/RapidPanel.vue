<script setup lang="ts">
// features/config/components/panels/RapidPanel.vue —— Rapid 转存（OpenList 秒传）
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

// 从属开关：只保留“流式 SHA1”这类行为开关。总开关（启用入口）提到 header 主开关，见下。
const RAPID_TOGGLES = [
  { id: 'cloud115_rapid_allow_hybrid_hash', label: '允许流式计算 SHA1 后秒传', desc: '原生哈希拿不到时，边下载边算 SHA1 再尝试秒传。' },
] as const

// 秒传模式：把「上传 fallback 开关 + 真实上传前确认」两个底层布尔收敛成一个三档选择，
// 数字/开关全藏进「高级」。模式是派生态（不单独存后端），选档时展开写回底层字段。
// - saveonly：只秒传，命中不了就失败，绝不耗流量。
// - confirm ：秒传优先；秒传不了先在 TG 问你要不要真实上传（推荐）。
// 秒传模式卡片：图标 + 标题 + 一句说明 + 选中指示，取代原本两个空矩形按钮。
// value / label 与后端派生逻辑不变，desc 挂进卡片、消灭底部游离 hint。
const RAPID_MODES = [
  {
    value: 'saveonly',
    label: '仅秒传',
    tag: '省流量',
    desc: '只做真秒传，不下载、不耗流量。命中不了就直接失败。',
    icon: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
  },
  {
    value: 'confirm',
    label: '秒传优先',
    tag: '大文件问我',
    desc: '能秒传就秒传；秒传不了先在 TG 问你要不要真实上传，确认后才下载。',
    icon: '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/>',
  },
] as const

// 默认上传上限：开启真实上传但用户没填上限时兜底给一个大值（200GB），避免上限=0 把一切挡回。
const DEFAULT_UPLOAD_MAX_BYTES = 200 * 1024 * 1024 * 1024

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

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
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

const rapidMode = computed<string>(() => {
  const enabled = truthy(store.current.cloud115_rapid_upload_fallback_enabled)
  // 只保留两档：开启真实上传即「大文件问我」（真实上传前恒定先 TG 确认，不再有静默上传档）。
  return enabled ? 'confirm' : 'saveonly'
})

function setRapidMode(mode: string): void {
  if (mode === 'saveonly') {
    store.setField('cloud115_rapid_upload_fallback_enabled', false)
    store.setField('cloud115_rapid_upload_fallback_confirm', false)
    return
  }
  // confirm：开启真实上传，且真实上传前恒定先 TG 确认；没设上限时兜底给默认大值。
  store.setField('cloud115_rapid_upload_fallback_enabled', true)
  store.setField('cloud115_rapid_upload_fallback_confirm', true)
  const cur = Number(store.current.cloud115_rapid_upload_fallback_max_bytes)
  if (!Number.isFinite(cur) || cur <= 0) {
    store.setField('cloud115_rapid_upload_fallback_max_bytes', DEFAULT_UPLOAD_MAX_BYTES)
  }
}

</script>

<template>
  <article class="svc-panel" data-panel="rapid">
    <PanelHeader
      :icon="RAPID_ICON"
      service="rapid"
      title="Rapid 转存"
      subtitle="OpenList 秒传 · 哈希命中 · 上传回退"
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
          <span class="svc-section-title">OpenList 连接</span>
        </div>
        <div class="svc-grid-2">
          <FieldInput
            id="cloud115_rapid_openlist_base_url"
            label="OpenList Base URL"
            type="url"
            placeholder="https://openlist.example.test"
            :icon="LINK_ICON"
          />
          <FieldSecret
            id="cloud115_rapid_openlist_token"
            label="OpenList Token"
            placeholder="OpenList API Token"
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
        <div class="rapid-toggles">
          <button
            v-for="t in RAPID_TOGGLES"
            :key="t.id"
            type="button"
            class="rapid-toggle"
            role="switch"
            :class="{ on: truthy(store.current[t.id]) }"
            :aria-checked="truthy(store.current[t.id])"
            @click="store.setField(t.id, !truthy(store.current[t.id]))"
          >
            <span class="rapid-toggle-text">
              <span class="rapid-toggle-label">{{ t.label }}</span>
              <span class="rapid-toggle-desc">{{ t.desc }}</span>
            </span>
            <span class="rapid-toggle-switch" aria-hidden="true"><span class="rapid-toggle-knob" /></span>
          </button>
        </div>
      </section>

      <details class="svc-section">
        <summary>秒传模式</summary>
        <div class="rapid-mode" role="radiogroup" aria-label="秒传模式">
          <button
            v-for="m in RAPID_MODES"
            :key="m.value"
            type="button"
            role="radio"
            class="rapid-mode-card"
            :class="{ active: m.value === rapidMode }"
            :aria-checked="m.value === rapidMode"
            @click="setRapidMode(m.value)"
          >
            <span class="rapid-mode-icon" aria-hidden="true">
              <svg
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                stroke-linecap="round"
                stroke-linejoin="round"
                v-html="m.icon"
              />
            </span>
            <span class="rapid-mode-text">
              <span class="rapid-mode-title">
                {{ m.label }}
                <span class="rapid-mode-tag">{{ m.tag }}</span>
              </span>
              <span class="rapid-mode-desc">{{ m.desc }}</span>
            </span>
            <span class="rapid-mode-check" aria-hidden="true" />
          </button>
        </div>
      </details>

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

/* 开关行：带说明的卡片行，右侧真实开关轨道，与秒传模式卡片视觉呼应。 */
.rapid-toggles {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
}
.rapid-toggle {
  display: flex;
  align-items: center;
  gap: 14px;
  width: 100%;
  text-align: left;
  padding: 12px 14px;
  border: 1px solid var(--border, #2a2f3a);
  border-radius: 11px;
  background: var(--surface-2, #1a1e27);
  cursor: pointer;
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-toggle:hover {
  border-color: var(--border-strong, #3a4150);
}
.rapid-toggle.on {
  border-color: color-mix(in srgb, var(--accent, #7c5cff) 45%, var(--border, #2a2f3a));
}
.rapid-toggle-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1 1 auto;
}
.rapid-toggle-label {
  font-size: var(--fs-base, 0.95rem);
  font-weight: 600;
  color: var(--text, #d0d4dc);
}
.rapid-toggle.on .rapid-toggle-label {
  color: var(--text-strong, #fff);
}
.rapid-toggle-desc {
  font-size: var(--fs-sm, 0.85rem);
  line-height: 1.45;
  color: var(--faint, #9699a6);
}
.rapid-toggle-switch {
  flex: 0 0 40px;
  width: 40px;
  height: 22px;
  border-radius: 999px;
  background: var(--border-strong, #3a4150);
  position: relative;
  transition: background var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-toggle.on .rapid-toggle-switch {
  background: var(--accent, #7c5cff);
}
.rapid-toggle-knob {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3);
  transition: transform var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-toggle.on .rapid-toggle-knob {
  transform: translateX(18px);
}

/* 秒传模式：图标 + 标题 + 说明 + 选中指示的卡片，取代原本两个空矩形按钮，消灭大留白。 */
.rapid-mode {
  display: grid;
  gap: 10px;
}
.rapid-mode-card {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  width: 100%;
  text-align: left;
  padding: 14px 16px;
  border: 1px solid var(--border, #2a2f3a);
  border-radius: 12px;
  background: var(--surface-2, #1a1e27);
  cursor: pointer;
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-mode-card:hover {
  border-color: var(--border-strong, #3a4150);
  background: var(--surface-1, #232833);
}
.rapid-mode-card.active {
  border-color: var(--accent, #7c5cff);
  background: color-mix(in srgb, var(--accent, #7c5cff) 8%, var(--surface-2, #1a1e27));
  box-shadow: 0 0 0 1px var(--accent, #7c5cff) inset;
}

.rapid-mode-icon {
  display: inline-grid;
  place-items: center;
  flex: 0 0 34px;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  color: var(--muted, #8a8f98);
  background: color-mix(in srgb, var(--muted, #8a8f98) 12%, transparent);
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-mode-card.active .rapid-mode-icon {
  color: var(--accent, #7c5cff);
  background: color-mix(in srgb, var(--accent, #7c5cff) 16%, transparent);
}

.rapid-mode-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  flex: 1 1 auto;
}
.rapid-mode-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-base, 0.95rem);
  font-weight: 600;
  color: var(--text, #d0d4dc);
}
.rapid-mode-card.active .rapid-mode-title {
  color: var(--text-strong, #fff);
}
.rapid-mode-tag {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
  padding: 1px 7px;
  border-radius: 999px;
  color: var(--faint, #9699a6);
  background: color-mix(in srgb, var(--muted, #8a8f98) 14%, transparent);
}
.rapid-mode-card.active .rapid-mode-tag {
  color: var(--accent, #7c5cff);
  background: color-mix(in srgb, var(--accent, #7c5cff) 15%, transparent);
}
.rapid-mode-desc {
  font-size: var(--fs-sm, 0.85rem);
  line-height: 1.5;
  color: var(--faint, #9699a6);
}

/* 选中指示点：右侧圆环，选中时填充强调色并打勾。 */
.rapid-mode-check {
  flex: 0 0 18px;
  width: 18px;
  height: 18px;
  margin-top: 2px;
  border-radius: 50%;
  border: 2px solid var(--border-strong, #3a4150);
  position: relative;
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-mode-card.active .rapid-mode-check {
  border-color: var(--accent, #7c5cff);
  background: var(--accent, #7c5cff);
}
.rapid-mode-card.active .rapid-mode-check::after {
  content: '';
  position: absolute;
  top: 2px;
  left: 5px;
  width: 4px;
  height: 8px;
  border: solid #fff;
  border-width: 0 2px 2px 0;
  transform: rotate(45deg);
}

@media (min-width: 720px) {
  .rapid-mode {
    grid-template-columns: 1fr 1fr;
  }
}
</style>
