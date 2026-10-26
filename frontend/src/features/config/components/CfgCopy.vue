<script setup lang="ts">
// features/config/components/CfgCopy.vue —— 只读地址 + 复制按钮
// 显示值和复制值可以不同：例如回调地址显示时把 token 打码，复制时给完整值。
// codeId 给测试和外部引用用：<code> 里只放显示值本身。

import { useToast } from '@/composables/useToast'
import { copyText } from '../copy'

interface Props {
  label: string
  value: string
  copyValue?: string
  codeId?: string
  badge?: string
  badgeTone?: 'ok' | 'warn' | 'idle'
}
const props = withDefaults(defineProps<Props>(), { badgeTone: 'idle' })

const toast = useToast()

async function copy(): Promise<void> {
  if (await copyText(props.copyValue ?? props.value)) toast.info('已复制到剪贴板')
  else toast.error('复制失败：浏览器拒绝访问剪贴板，请手动选中复制')
}
</script>

<template>
  <div class="cfg-copy">
    <div class="cfg-copy-head">
      <span class="cfg-copy-label">{{ label }}</span>
      <span v-if="badge" class="cfg-copy-badge" :data-tone="badgeTone">{{ badge }}</span>
    </div>
    <div class="cfg-copy-row">
      <code :id="codeId" class="cfg-copy-value">{{ value }}</code>
      <button type="button" class="cfg-copy-btn" :aria-label="`复制${label}`" @click="copy">
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <rect x="9" y="9" width="13" height="13" rx="2" />
          <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
        </svg>
        复制
      </button>
    </div>
  </div>
</template>

<style scoped>
.cfg-copy {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.cfg-copy-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.cfg-copy-label {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-strong);
}
.cfg-copy-badge {
  font-size: var(--fs-xs);
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid var(--border);
  color: var(--muted);
}
.cfg-copy-badge[data-tone='ok'] {
  color: var(--state-success);
  border-color: color-mix(in srgb, var(--state-success) 35%, transparent);
}
.cfg-copy-badge[data-tone='warn'] {
  color: var(--state-warning);
  border-color: color-mix(in srgb, var(--state-warning) 40%, transparent);
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
}
.cfg-copy-row {
  display: flex;
  align-items: stretch;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-2);
  overflow: hidden;
}
.cfg-copy-value {
  flex: 1 1 auto;
  min-width: 0;
  padding: 9px 12px;
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
  color: var(--text);
  overflow-wrap: anywhere;
}
.cfg-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 14px;
  border-left: 1px solid var(--border);
  font-size: var(--fs-sm);
  color: var(--muted);
  cursor: pointer;
  white-space: nowrap;
}
.cfg-copy-btn:hover {
  color: var(--text-strong);
  background: var(--surface-3);
}
</style>
