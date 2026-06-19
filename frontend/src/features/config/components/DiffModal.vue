<script setup lang="ts">
// features/config/components/DiffModal.vue —— 保存前预览未保存变更
// 旧版蓝本：templates/pages/admin_config.html #diffModal + static/admin_config/src/boot/dataLayer.js openDiffModal
// 区块：modal-overlay.open > modal.modal-lg > modal-header/body/footer; body 用 .diff-list > .diff-group(.diff-group-head + .diff-row * N)
// 按服务分组展示 dirtyKeys 的 before → after，敏感字段值被 mask。

import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useConfigStore } from '../store'
import { useDialogA11y } from '@/composables/useDialogA11y'
import { FIELD_REGISTRY } from '../fieldRegistry'
import type { ServiceId } from '../api'

const props = defineProps<{ open: boolean; saving?: boolean }>()
const emit = defineEmits<{ close: []; confirm: [] }>()

const dialogRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => props.open,
  container: dialogRef,
  onClose: () => emit('close'),
  lockScroll: false,
})

const store = useConfigStore()
const { original, current, dirtyKeys } = storeToRefs(store)

interface DiffRow {
  id: string
  label: string
  before: string
  after: string
  sensitive: boolean
}

const SERVICE_LABELS: Record<ServiceId, string> = {
  emby: 'Emby',
  tmdb: 'TMDB',
  webhook: 'Webhook',
  notifier: 'Notifier',
  telegram: 'Telegram',
  cloud115: '115 网盘',
  cd2: 'CloudDrive2',
  rapid: 'Rapid 转存',
  forward: 'Forward Bridge',
  hdhive: 'HDHive',
}

function stringify(v: unknown): string {
  if (v === null || v === undefined || v === '') return '∅'
  if (Array.isArray(v)) return v.length === 0 ? '[]' : JSON.stringify(v)
  return JSON.stringify(v)
}

function maskValue(value: string, isSensitive: boolean): string {
  if (!isSensitive) return value
  if (value === '∅' || value === '[]') return value
  return '••••••'
}

const groups = computed(() => {
  const byService = new Map<ServiceId | '_other', DiffRow[]>()
  for (const k of dirtyKeys.value) {
    const meta = FIELD_REGISTRY[k]
    const svc: ServiceId | '_other' = meta?.service ?? '_other'
    const row: DiffRow = {
      id: k,
      label: meta?.field ?? k,
      before: stringify(original.value[k]),
      after: stringify(current.value[k]),
      sensitive: !!meta?.sensitive,
    }
    if (!byService.has(svc)) byService.set(svc, [])
    byService.get(svc)!.push(row)
  }
  return [...byService.entries()].map(([svc, rows]) => ({
    service: svc,
    title: svc === '_other' ? '其它' : (SERVICE_LABELS[svc as ServiceId] ?? svc),
    rows,
  }))
})

const totalCount = computed(() => dirtyKeys.value.length)

function onBackdrop(e: MouseEvent): void {
  if (e.target === e.currentTarget) emit('close')
}

watch(
  () => props.open,
  (v) => {
    if (typeof document !== 'undefined') {
      document.body.classList.toggle('modal-open', !!v)
    }
  },
)

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.body.classList.remove('modal-open')
})
</script>

<template>
  <Teleport to="body">
    <div v-if="props.open" class="legacy-page legacy-page-config">
      <div
        class="modal-overlay open"
        id="diffModal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="diffModalTitle"
        @click="onBackdrop"
      >
        <div ref="dialogRef" class="modal modal-lg" tabindex="-1">
          <div class="modal-header">
            <h3 id="diffModalTitle">未保存的变更</h3>
            <button class="modal-close" type="button" aria-label="关闭" @click="emit('close')">
              &times;
            </button>
          </div>
          <div class="modal-body" id="diffModalBody">
            <div v-if="totalCount === 0" class="cmd-empty">没有未保存的更改</div>
            <div v-else class="diff-list">
              <div v-for="g in groups" :key="g.service" class="diff-group">
                <div class="diff-group-head">{{ g.title }}</div>
                <div v-for="row in g.rows" :key="row.id" class="diff-row">
                  <span class="diff-key">{{ row.label }}</span>
                  <span class="diff-arrow">→</span>
                  <div>
                    <div class="diff-val old">{{ maskValue(row.before, row.sensitive) }}</div>
                    <div class="diff-val new">{{ maskValue(row.after, row.sensitive) }}</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
          <div class="modal-footer">
            <button
              class="btn btn-secondary"
              type="button"
              :disabled="props.saving"
              @click="emit('close')"
            >
              关闭
            </button>
            <button
              class="btn btn-primary"
              type="button"
              id="btnDiffApply"
              :disabled="props.saving || totalCount === 0"
              @click="emit('confirm')"
            >
              <svg
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <path d="M5 13l4 4L19 7" />
              </svg>
              {{ props.saving ? '保存中…' : `应用全部 (${totalCount})` }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* Diff Modal 内部样式（原 config.css modals 段 diff 部分迁入，去 .legacy-page-config 前缀）。
   .cmd-empty 空状态 / .modal* 容器属共享 shell,保留在 config.css 全局层。
   本组件经 Teleport 到 body 但自带 .legacy-page-config 根,CSS 变量继承正常。 */
.diff-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 60dvh;
  overflow-y: auto;
}
.diff-group {
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
}
.diff-group-head {
  padding: 8px 12px;
  background: var(--surface-2);
  font-size: var(--fs-xs);
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--muted);
}
.diff-row {
  display: grid;
  grid-template-columns: minmax(160px, 1fr) auto minmax(160px, 1fr);
  gap: 8px;
  padding: 8px 12px;
  border-top: 1px solid var(--border);
  align-items: center;
  font-size: var(--fs-sm);
}
.diff-row > .diff-key {
  font-weight: 600;
  color: var(--text);
}
.diff-row > .diff-arrow {
  color: var(--faint);
  text-align: center;
}
.diff-row > .diff-val {
  color: var(--muted);
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
  word-break: break-all;
}
.diff-val.new {
  color: var(--state-success);
}
.diff-val.old {
  color: var(--state-error);
  text-decoration: line-through;
  opacity: 0.8;
}
@media (max-width: 720px) {
  .diff-row {
    grid-template-columns: 1fr;
    gap: 4px;
  }
  .diff-row > .diff-arrow {
    display: none;
  }
}
/* .modal-lg 宽度变体私有样式（从 config.css 迁入）；.modal/.modal-header 容器留全局（多 modal 共享）。 */
.modal-lg {
  max-width: 760px;
}
</style>
