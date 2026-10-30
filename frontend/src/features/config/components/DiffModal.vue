<script setup lang="ts">
// features/config/components/DiffModal.vue —— 保存前预览未保存变更
// 旧版蓝本：templates/pages/admin_config.html #diffModal + static/admin_config/src/boot/dataLayer.js openDiffModal
// 区块：modal-overlay.open > modal.modal-lg > modal-header/body/footer; body 用 .diff-list > .diff-group(.diff-group-head + .diff-row * N)
// 按服务分组展示 dirtyKeys 的 before → after，敏感字段值被 mask。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useConfigStore } from '../store'
import Icon from '@/components/Icon.vue'
import Modal from '@/components/Modal.vue'
import { FIELD_REGISTRY } from '../fieldRegistry'
import type { ServiceId } from '../api'
import type { FieldIssue } from '../store'

// blocked：改过的字段里还要先改的项（store.fieldIssues），非空时不能应用
const props = withDefaults(
  defineProps<{ open: boolean; saving?: boolean; blocked?: FieldIssue[] }>(),
  { saving: false, blocked: () => [] },
)
const emit = defineEmits<{ close: []; confirm: [] }>()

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
  forward: 'Forward / Rex 订阅桥',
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
</script>

<template>
  <Modal
    :open="props.open"
    id="diffModal"
    feature="config"
    title="未保存的变更"
    max-width="760px"
    :lock-scroll="false"
    @close="emit('close')"
  >
    <div id="diffModalBody">
      <div v-if="props.blocked.length" class="diff-blocked" role="alert">
        <b>{{ props.blocked.length }} 项要先改才能保存</b>
        <ul>
          <li v-for="issue in props.blocked" :key="issue.id">
            <span>{{ issue.text }}</span>
            <button
              class="diff-blocked-revert"
              type="button"
              data-action="revert-field-issue"
              :aria-label="`把「${issue.label}」恢复原值`"
              @click="store.revertFields(issue.ids)"
            >
              恢复原值
            </button>
          </li>
        </ul>
      </div>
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

    <template #footer>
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
        :disabled="props.saving || totalCount === 0 || props.blocked.length > 0"
        @click="emit('confirm')"
      >
        <Icon name="check" />
        {{ props.saving ? '保存中…' : `应用全部 (${totalCount})` }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
/* Diff Modal 内部样式（原 config.css modals 段 diff 部分迁入）。modal 外框/遮罩由共享
   Modal.vue 提供；以下是 slot 内容私有样式（保留本组件 data-v，CSS 变量由 Modal 根 .legacy-page 继承）。 */
.diff-blocked {
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid color-mix(in srgb, var(--state-error) 40%, var(--border));
  border-radius: 10px;
  background: color-mix(in srgb, var(--state-error) 9%, transparent);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.diff-blocked b {
  color: color-mix(in srgb, var(--state-error) 70%, var(--text-strong));
}
.diff-blocked ul {
  margin: 4px 0 0;
  padding-left: 18px;
}
.diff-blocked li + li {
  margin-top: 4px;
}
.diff-blocked-revert {
  margin-left: 8px;
  padding: 1px 9px;
  border: 1px solid color-mix(in srgb, var(--state-error) 35%, var(--border));
  border-radius: 999px;
  background: var(--bg);
  color: var(--text-strong);
  font: inherit;
  font-size: var(--fs-xs);
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}
.diff-blocked-revert:hover {
  border-color: color-mix(in srgb, var(--state-error) 65%, var(--border));
}
.diff-blocked-revert:focus-visible {
  outline: 2px solid var(--state-error);
  outline-offset: 2px;
}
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
</style>
