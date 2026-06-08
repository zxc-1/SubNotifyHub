<script setup lang="ts">
// features/dedup/components/OperationsTable.vue —— 操作日志：分页表 + 撤销动作
// 旧版蓝本：static/admin_dedup/src/pages/settings/operationsTable.js

import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useVirtualList } from '@/composables/useVirtualList'
import { useDedupStore } from '../store'
import type { OperationItem } from '../api'
import { formatBytes, formatDateTime, formatNumber, relativeTime } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { settings } = storeToRefs(store)

const totalPages = computed(() =>
  Math.max(1, Math.ceil(settings.value.operations.total / settings.value.operations.page_size)),
)
const {
  containerRef: virtualOpsContainerRef,
  containerStyle: virtualOpsContainerStyle,
  visibleItems: virtualOps,
  paddingTop: virtualOpsPaddingTop,
  paddingBottom: virtualOpsPaddingBottom,
} = useVirtualList<OperationItem>({
  items: computed(() => settings.value.operations.items),
  itemHeight: 58,
  overscan: 6,
})

function setPage(p: number): void {
  settings.value.operations.page = Math.max(1, Math.min(totalPages.value, p))
  void store.loadOperations()
}

const OP_TYPE_LABEL: Record<string, { text: string; cls: string }> = {
  move: { text: '移动', cls: '' },
  trash: { text: '回收站', cls: 'warning' },
  delete: { text: '删除', cls: 'error' },
  clean: { text: '清理', cls: '' },
  whitelist: { text: '加白', cls: 'success' },
}

const STATUS_LABEL: Record<string, { text: string; cls: string }> = {
  success: { text: '已完成', cls: 'success' },
  completed: { text: '已完成', cls: 'success' },
  partial: { text: '部分成功', cls: 'warning' },
  failed: { text: '失败', cls: 'error' },
  undone: { text: '已撤销', cls: '' },
}

function badgeOpType(op: OperationItem): { text: string; cls: string } {
  const key = String((op as { op_type?: string }).op_type ?? op.kind ?? '').toLowerCase()
  return OP_TYPE_LABEL[key] ?? { text: key || '—', cls: '' }
}
function badgeStatus(op: OperationItem): { text: string; cls: string } {
  const key = String(op.status ?? '').toLowerCase()
  return STATUS_LABEL[key] ?? { text: op.status ?? '—', cls: '' }
}
function tsOf(op: OperationItem): number | string | undefined {
  return (op as { created_at?: number }).created_at ?? op.ts
}
function fileCountOf(op: OperationItem): number | undefined {
  return (op as { file_count?: number }).file_count ?? op.target_count
}
function totalSizeOf(op: OperationItem): number {
  return Number((op as { total_size?: number }).total_size ?? 0)
}
function canUndo(op: OperationItem): boolean {
  return Boolean((op as { can_undo?: boolean }).can_undo ?? op.undoable)
}
function undoneAt(op: OperationItem): number | undefined {
  return (op as { undone_at?: number }).undone_at
}
function undoLeftText(op: OperationItem): string {
  if (canUndo(op)) return '可撤销'
  return undoneAt(op) ? '已撤销' : '不可撤销'
}

async function onUndo(op: OperationItem): Promise<void> {
  const ok = await confirm({
    title: '撤销该操作？',
    message: '将把已清理文件恢复到原位置。仅 5 分钟内可撤销，超出时间窗后失败。',
    okText: '撤销',
  })
  if (!ok) return
  try {
    await store.api.operations.undo(op.op_id)
    toast.success('操作已撤销')
    await store.loadOperations()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '撤销失败')
  }
}

onMounted(() => {
  void store.loadOperations()
})
</script>

<template>
  <div class="operations-card">
    <div class="dedup-card">
      <div class="dedup-card-header">
        <div class="dedup-card-title">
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
            <line x1="8" y1="6" x2="21" y2="6" />
            <line x1="8" y1="12" x2="21" y2="12" />
            <line x1="8" y1="18" x2="21" y2="18" />
            <line x1="3" y1="6" x2="3.01" y2="6" />
            <line x1="3" y1="12" x2="3.01" y2="12" />
            <line x1="3" y1="18" x2="3.01" y2="18" />
          </svg>
          <span>操作日志</span>
        </div>
        <div class="dedup-card-actions">
          <button
            class="btn btn-ghost btn-sm"
            type="button"
            data-act="refresh"
            @click="store.loadOperations()"
          >
            刷新
          </button>
        </div>
      </div>
      <div class="dedup-card-body" style="padding: 0">
        <div
          id="ops-wrap"
          ref="virtualOpsContainerRef"
          class="ops-wrap"
          :style="virtualOpsContainerStyle"
        >
          <template v-if="!settings.operations.items.length && !settings.operations.loading">
            <div class="empty-state"><h3>暂无操作日志</h3></div>
          </template>
          <template v-else>
            <table class="dt-table">
              <thead>
                <tr>
                  <th style="width: 90px">类型</th>
                  <th style="width: 140px">时间</th>
                  <th style="width: 80px">文件</th>
                  <th style="width: 120px">大小</th>
                  <th style="width: 100px">状态</th>
                  <th style="width: 130px">撤销前可用</th>
                  <th style="width: 90px"></th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="virtualOpsPaddingTop !== '0px'" class="virtual-spacer" aria-hidden="true">
                  <td
                    :style="{ height: virtualOpsPaddingTop, padding: 0, borderBottom: 0 }"
                    colspan="7"
                  ></td>
                </tr>
                <tr v-for="{ data: op } in virtualOps" :key="op.op_id" :data-op-id="op.op_id">
                  <td>
                    <span class="chip" :class="badgeOpType(op).cls">{{
                      badgeOpType(op).text
                    }}</span>
                  </td>
                  <td>
                    <span class="muted">{{ formatDateTime(tsOf(op)) }}</span>
                    <br />
                    <span class="faint" style="font-size: 11px; color: var(--faint)">{{
                      relativeTime(tsOf(op))
                    }}</span>
                  </td>
                  <td>{{ formatNumber(fileCountOf(op)) }}</td>
                  <td>{{ formatBytes(totalSizeOf(op)) }}</td>
                  <td>
                    <span class="chip" :class="badgeStatus(op).cls">{{
                      badgeStatus(op).text
                    }}</span>
                  </td>
                  <td>{{ undoLeftText(op) }}</td>
                  <td class="dt-row-actions">
                    <button
                      v-if="canUndo(op)"
                      class="btn btn-secondary btn-xs"
                      type="button"
                      data-act="undo"
                      @click="onUndo(op)"
                    >
                      撤销
                    </button>
                  </td>
                </tr>
                <tr
                  v-if="virtualOpsPaddingBottom !== '0px'"
                  class="virtual-spacer"
                  aria-hidden="true"
                >
                  <td
                    :style="{ height: virtualOpsPaddingBottom, padding: 0, borderBottom: 0 }"
                    colspan="7"
                  ></td>
                </tr>
              </tbody>
            </table>
          </template>
        </div>
        <div class="dedup-pager" id="ops-pager">
          <template v-if="settings.operations.total > 0">
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              data-act="prev"
              :disabled="settings.operations.page <= 1"
              @click="setPage(settings.operations.page - 1)"
            >
              上一页
            </button>
            <span class="pager-info">
              {{ settings.operations.page }} / {{ totalPages }} · 共
              {{ formatNumber(settings.operations.total) }}
            </span>
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              data-act="next"
              :disabled="settings.operations.page >= totalPages"
              @click="setPage(settings.operations.page + 1)"
            >
              下一页
            </button>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>
