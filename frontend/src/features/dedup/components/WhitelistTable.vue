<script setup lang="ts">
// features/dedup/components/WhitelistTable.vue —— 白名单：分页表格 + 新增弹窗 + 删除
// 旧版蓝本：static/admin_dedup/src/pages/settings/whitelistTable.js

import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDialogA11y } from '@/composables/useDialogA11y'
import DataTable, { type DataTableColumn } from '@/components/DataTable.vue'
import { useDedupStore } from '../store'
import type { WhitelistItem } from '../api'
import { formatDateTime, formatNumber } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { settings } = storeToRefs(store)

const WL_COLUMNS: DataTableColumn[] = [
  { key: 'type', header: '类型', width: '60px' },
  { key: 'path', header: '路径' },
  { key: 'added', header: '添加于', width: '140px' },
  { key: 'reason', header: '原因' },
  { key: 'actions', width: '60px', cellClass: 'dt-row-actions' },
]

const modalOpen = ref(false)
const modalRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => modalOpen.value,
  container: modalRef,
  onClose: () => {
    modalOpen.value = false
  },
})
const modalKind = ref<'file' | 'directory'>('file')
const inputPath = ref('')
const inputReason = ref('')
const pathError = ref('')
const submitting = ref(false)

const totalPages = computed(() =>
  Math.max(1, Math.ceil(settings.value.whitelist.total / settings.value.whitelist.page_size)),
)

function kindOf(it: WhitelistItem): 'file' | 'directory' {
  const v = (it.item_type as string) ?? it.kind
  return v === 'directory' ? 'directory' : 'file'
}
function pathOf(it: WhitelistItem): string {
  return (it.path as string) ?? it.value ?? ''
}
function reasonOf(it: WhitelistItem): string {
  return ((it.reason as string) ?? '') as string
}

function openAdd(kind: 'file' | 'directory'): void {
  modalKind.value = kind
  inputPath.value = ''
  inputReason.value = ''
  pathError.value = ''
  modalOpen.value = true
}

async function onSubmit(): Promise<void> {
  const path = inputPath.value.trim()
  const reason = inputReason.value.trim()
  if (!path) {
    pathError.value = '请填写路径'
    if (typeof document !== 'undefined') {
      requestAnimationFrame(() => document.getElementById('wl-add-path')?.focus())
    }
    return
  }
  pathError.value = ''
  submitting.value = true
  try {
    if (modalKind.value === 'file') await store.api.whitelist.addFile(path, reason || undefined)
    else await store.api.whitelist.addDirectory(path, reason || undefined)
    toast.success('已加入白名单')
    modalOpen.value = false
    settings.value.whitelist.page = 1
    await store.loadWhitelist()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '添加失败')
  } finally {
    submitting.value = false
  }
}

async function onDelete(itemId: string): Promise<void> {
  const ok = await confirm({
    title: '从白名单移除？',
    message: '该项今后将不再受白名单保护，可能在下次扫描中被识别为重复。',
    okText: '移除',
    danger: true,
  })
  if (!ok) return
  try {
    await store.api.whitelist.remove(itemId)
    toast.success('已移除')
    await store.loadWhitelist()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除失败')
  }
}

function setPage(p: number): void {
  settings.value.whitelist.page = Math.max(1, Math.min(totalPages.value, p))
  void store.loadWhitelist()
}

onMounted(() => {
  void store.loadWhitelist()
})
</script>

<template>
  <div class="whitelist-card">
    <DataTable
      :columns="WL_COLUMNS"
      :items="settings.whitelist.items"
      :row-key="(it: WhitelistItem) => it.item_id"
      :loading="settings.whitelist.loading"
      wrap-id="wl-table-wrap"
      wrap-class="wl-table-wrap"
      :pagination="{
        page: settings.whitelist.page,
        total: settings.whitelist.total,
        pageSize: settings.whitelist.page_size,
      }"
      @update:page="setPage"
    >
      <template #title>
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
        </svg>
        <span>白名单</span>
      </template>
      <template #actions>
        <button
          class="btn btn-secondary btn-sm"
          type="button"
          data-act="add-file"
          @click="openAdd('file')"
        >
          ＋ 文件
        </button>
        <button
          class="btn btn-secondary btn-sm"
          type="button"
          data-act="add-dir"
          @click="openAdd('directory')"
        >
          ＋ 目录
        </button>
      </template>

      <template #empty>
        <div class="empty-state">
          <h3>白名单为空</h3>
          <p>从重复组抽屉的「加白」按钮可快速添加</p>
        </div>
      </template>

      <template #cell-type="{ row: it }">
        <span class="chip" :class="{ info: kindOf(it) === 'directory' }">
          {{ kindOf(it) === 'directory' ? '目录' : '文件' }}
        </span>
      </template>
      <template #cell-path="{ row: it }">
        <code style="font-family: ui-monospace, Menlo, monospace; font-size: var(--fs-sm)">{{
          pathOf(it)
        }}</code>
      </template>
      <template #cell-added="{ row: it }">
        {{ it.added_at ? formatDateTime(it.added_at) : '' }}
      </template>
      <template #cell-reason="{ row: it }">{{ reasonOf(it) }}</template>
      <template #cell-actions="{ row: it }">
        <button
          class="btn btn-ghost btn-xs"
          type="button"
          data-act="remove"
          aria-label="删除"
          @click="onDelete(it.item_id)"
        >
          删除
        </button>
      </template>

      <template #pager-info>
        {{ settings.whitelist.page }} / {{ totalPages }} · 共
        {{ formatNumber(settings.whitelist.total) }}
      </template>
    </DataTable>

    <div
      v-if="modalOpen"
      id="wl-add-modal"
      class="modal-overlay open"
      @click.self="modalOpen = false"
    >
      <div ref="modalRef" class="modal modal-md" role="dialog" aria-modal="true" tabindex="-1">
        <div class="modal-header">
          <h3 id="wl-add-title">
            {{ modalKind === 'directory' ? '添加目录到白名单' : '添加文件到白名单' }}
          </h3>
          <button class="modal-close" type="button" aria-label="关闭" @click="modalOpen = false">
            ×
          </button>
        </div>
        <div class="modal-body">
          <div class="form-field">
            <label class="form-label" for="wl-add-path">
              路径 <span class="wl-required" aria-hidden="true">*</span>
            </label>
            <input
              v-model="inputPath"
              type="text"
              class="form-input code"
              :class="{ 'is-invalid': pathError }"
              id="wl-add-path"
              placeholder="/媒体/电影/My Title.mkv"
              autocomplete="off"
              spellcheck="false"
              autocapitalize="off"
              aria-required="true"
              aria-describedby="wl-add-path-error"
              :aria-invalid="pathError ? 'true' : undefined"
              @input="pathError = ''"
            />
            <span
              v-if="pathError"
              class="wl-error"
              id="wl-add-path-error"
              role="alert"
              aria-live="polite"
              >{{ pathError }}</span
            >
            <span class="form-hint">支持完整路径；目录类型按前缀匹配</span>
          </div>
          <div class="form-field" style="margin-top: 12px">
            <label class="form-label">原因（可选）</label>
            <input
              v-model="inputReason"
              type="text"
              class="form-input"
              id="wl-add-reason"
              placeholder="例：预告片不去重"
              autocomplete="off"
            />
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn btn-secondary" type="button" @click="modalOpen = false">取消</button>
          <button
            class="btn btn-primary"
            id="wl-add-confirm"
            type="button"
            :disabled="submitting"
            @click="onSubmit"
          >
            {{ submitting ? '添加中…' : '添加' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 白名单新增弹窗：路径必填的内联校验样式（与 hotlist .is-invalid 视觉对齐） */
.form-input.is-invalid {
  border-color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 4%, transparent);
}
.form-input.is-invalid:focus {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--state-error) 15%, transparent);
}
.wl-required {
  color: var(--state-error);
  margin-left: 2px;
  font-weight: 700;
}
.wl-error {
  display: block;
  margin-top: 6px;
  font-size: var(--fs-sm);
  color: var(--state-error);
  line-height: 1.4;
}
</style>
