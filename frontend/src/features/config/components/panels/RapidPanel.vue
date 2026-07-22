<script setup lang="ts">
// features/config/components/panels/RapidPanel.vue —— Rapid 转存（OpenList 秒传）
// 字段 group 仍属 cloud115（见 fieldRegistry），仅在 rail 上与 115 网盘平级独立成页。
// 任务监控/重试界面在 features/rapid/RapidTasksPage.vue（路由 /admin/rapid），此处只管配置。

import { computed } from 'vue'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'
import RapidCapabilityStatus from '../RapidCapabilityStatus.vue'
import { useConfigStore } from '../../store'

const RAPID_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`

// 秒传模式：把「上传 fallback 开关 + 真实上传前确认」两个底层布尔收敛成一个三档选择，
// 数字/开关全藏进「高级」。模式是派生态（不单独存后端），选档时展开写回底层字段。
// - saveonly：只秒传，命中不了就失败，绝不耗流量。
// - confirm ：秒传优先；秒传不了先在 TG 问你要不要真实上传（推荐）。
const RAPID_MODES = [
  { value: 'saveonly', label: '仅秒传 · 省流量' },
  { value: 'confirm', label: '秒传优先 · 大文件问我' },
] as const

const MODE_HINT: Record<string, string> = {
  saveonly: '只做真秒传（不下载、不耗流量）。命中不了就直接失败，适合只想白嫖秒传的场景。',
  confirm: '能秒传就秒传；秒传不了会先在 TG 问你「要不要真实上传（耗流量）」，你点确认才下载上传。',
}

// 默认上传上限：开启真实上传但用户没填上限时兜底给一个大值（200GB），避免上限=0 把一切挡回。
const DEFAULT_UPLOAD_MAX_BYTES = 200 * 1024 * 1024 * 1024

const store = useConfigStore()

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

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

const modeHint = computed(() => MODE_HINT[rapidMode.value] ?? '')
</script>

<template>
  <article class="svc-panel" data-panel="rapid">
    <PanelHeader
      :icon="RAPID_ICON"
      service="rapid"
      title="Rapid 转存"
      subtitle="OpenList 秒传 · 哈希命中 · 上传回退"
    />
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
          />
          <FieldSecret
            id="cloud115_rapid_openlist_token"
            label="OpenList Token"
            placeholder="OpenList API Token"
            hint="敏感字段，只写入请求体，不在页面 diff 中明文展示"
          />
        </div>
        <RapidCapabilityStatus />
        <div class="form-check-group">
          <FieldCheckbox id="cloud115_rapid_enabled" label="启用 Rapid 转存入口" />
          <FieldCheckbox id="cloud115_rapid_allow_hybrid_hash" label="允许流式计算 SHA1 后秒传" />
        </div>
      </section>

      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">秒传模式</span>
        </div>
        <div class="rapid-mode" role="tablist">
          <button
            v-for="m in RAPID_MODES"
            :key="m.value"
            type="button"
            class="rapid-mode-item"
            :class="{ active: m.value === rapidMode }"
            :aria-selected="m.value === rapidMode"
            @click="setRapidMode(m.value)"
          >
            {{ m.label }}
          </button>
        </div>
        <span class="form-hint">{{ modeHint }}</span>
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
/* 秒传模式：三档卡片式按钮，纵向排列、清晰描边，避免长中文标签在 inline 分段控件里挤成一团。 */
.rapid-mode {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rapid-mode-item {
  width: 100%;
  text-align: left;
  padding: 12px 14px;
  border: 1px solid var(--border, #2a2f3a);
  border-radius: 9px;
  background: var(--surface-2, #1a1e27);
  color: var(--muted, #8a8f98);
  font-size: var(--fs-sm, 0.9rem);
  font-weight: 500;
  cursor: pointer;
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}
.rapid-mode-item:hover {
  color: var(--text, #d0d4dc);
  border-color: var(--border-strong, #3a4150);
}
.rapid-mode-item.active {
  background: var(--surface-1, #232833);
  color: var(--text-strong, #fff);
  border-color: var(--accent, #7c5cff);
  box-shadow: 0 0 0 1px var(--accent, #7c5cff) inset;
}

@media (min-width: 720px) {
  .rapid-mode {
    flex-direction: row;
  }
  .rapid-mode-item {
    flex: 1;
    text-align: center;
  }
}
</style>
