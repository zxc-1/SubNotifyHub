<script setup lang="ts">
// features/dedup/components/PendingTable.vue —— 待确认队列：多选 + 批量通过/拒绝
// 旧版蓝本：static/admin_dedup/src/pages/settings/pendingTable.js

import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useVirtualList } from '@/composables/useVirtualList'
import { useDedupStore } from '../store'
import type { PendingItem } from '../api'
import { formatBytes, formatDateTime, formatNumber } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { settings } = storeToRefs(store)

interface FileLike {
  name?: string
  path?: string
  size?: number
  quality_score?: number
}

const totalPages = computed(() =>
  Math.max(1, Math.ceil(settings.value.pending.total / settings.value.pending.page_size)),
)

const allSelected = computed(() => {
  const items = settings.value.pending.items
  return items.length > 0 && items.every((it) => settings.value.pendingSelected.has(it.item_id))
})
const {
  containerRef: virtualPendingContainerRef,
  containerStyle: virtualPendingContainerStyle,
  visibleItems: virtualPending,
  paddingTop: virtualPendingPaddingTop,
  paddingBottom: virtualPendingPaddingBottom,
} = useVirtualList<PendingItem>({
  items: computed(() => settings.value.pending.items),
  itemHeight: 92,
  overscan: 5,
})

function newFileOf(it: PendingItem): FileLike {
  const raw = (it as { new_file?: FileLike }).new_file
  if (raw && typeof raw === 'object') return raw
  return { name: it.title, path: it.path }
}
function existingFilesOf(it: PendingItem): FileLike[] {
  const raw = (it as { existing_files?: FileLike[] }).existing_files
  return Array.isArray(raw) ? raw : []
}
function matchTypeOf(it: PendingItem): string {
  return ((it as { match_type?: string }).match_type ?? it.reason ?? '?') as string
}
function similarityOf(it: PendingItem): number | undefined {
  return (it as { similarity_score?: number }).similarity_score
}
function tsOf(it: PendingItem): number | string | undefined {
  return (it as { created_at?: number }).created_at ?? it.ts
}
function scoreText(s?: number): string {
  return s == null ? '' : s.toFixed(1)
}

function toggle(id: string): void {
  store.togglePendingSelect(id)
}

function toggleAll(): void {
  const items = settings.value.pending.items
  if (allSelected.value) {
    store.clearPendingSelect()
  } else {
    items.forEach((it) => {
      if (!settings.value.pendingSelected.has(it.item_id)) store.togglePendingSelect(it.item_id)
    })
  }
}

function setPage(p: number): void {
  settings.value.pending.page = Math.max(1, Math.min(totalPages.value, p))
  void store.loadPending()
}

async function batchAction(kind: 'approve' | 'reject'): Promise<void> {
  const ids = Array.from(settings.value.pendingSelected)
  if (!ids.length) {
    toast.info('请先勾选条目')
    return
  }
  const ok = await confirm({
    title: kind === 'approve' ? `批量确认 ${ids.length} 条？` : `批量拒绝 ${ids.length} 条？`,
    message:
      kind === 'approve'
        ? '将按当前监控策略对所选项执行处理。'
        : '拒绝后这些条目将从待确认列表移除。',
    okText: kind === 'approve' ? '确认' : '拒绝',
    danger: kind === 'reject',
  })
  if (!ok) return
  try {
    if (kind === 'approve') await store.api.pending.batchApprove({ item_ids: ids })
    else await store.api.pending.batchReject({ item_ids: ids })
    toast.success(kind === 'approve' ? '已批量确认' : '已批量拒绝')
    store.clearPendingSelect()
    await store.loadPending()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量操作失败')
  }
}

async function singleAction(item: PendingItem, kind: 'approve' | 'reject'): Promise<void> {
  try {
    if (kind === 'approve') await store.api.pending.approve(item.item_id)
    else await store.api.pending.reject(item.item_id)
    toast.success(kind === 'approve' ? '已确认' : '已拒绝')
    await store.loadPending()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '操作失败')
  }
}

onMounted(() => {
  void store.loadPending()
})
</script>

<template>
  <div class="pending-card">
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
            <path
              d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
            />
            <line x1="12" y1="9" x2="12" y2="13" />
            <line x1="12" y1="17" x2="12.01" y2="17" />
          </svg>
          <span>待确认队列</span>
          <span class="chip warning" id="pd-count">{{ settings.pending.total }}</span>
        </div>
        <div class="dedup-card-actions">
          <button
            class="btn btn-ghost btn-sm"
            type="button"
            data-act="refresh"
            @click="store.loadPending()"
          >
            刷新
          </button>
          <button
            class="btn btn-secondary btn-sm"
            type="button"
            data-act="batch-approve"
            :disabled="!settings.pendingSelected.size"
            @click="batchAction('approve')"
          >
            批量确认
          </button>
          <button
            class="btn btn-ghost btn-sm"
            type="button"
            data-act="batch-reject"
            :disabled="!settings.pendingSelected.size"
            @click="batchAction('reject')"
          >
            批量拒绝
          </button>
        </div>
      </div>
      <div class="dedup-card-body" style="padding: 0">
        <div
          id="pd-wrap"
          ref="virtualPendingContainerRef"
          class="pd-wrap"
          :style="virtualPendingContainerStyle"
        >
          <template v-if="!settings.pending.items.length && !settings.pending.loading">
            <div class="empty-state">
              <h3>队列为空</h3>
              <p>当监控策略为「加入待确认」时，重复事件会出现在这里</p>
            </div>
          </template>
          <template v-else>
            <table class="dt-table pd-table">
              <thead>
                <tr>
                  <th style="width: 36px">
                    <input
                      type="checkbox"
                      id="pd-check-all"
                      :checked="allSelected"
                      @change="toggleAll"
                    />
                  </th>
                  <th>新文件</th>
                  <th>对照</th>
                  <th style="width: 90px">匹配</th>
                  <th style="width: 140px">时间</th>
                  <th style="width: 170px"></th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-if="virtualPendingPaddingTop !== '0px'"
                  class="virtual-spacer"
                  aria-hidden="true"
                >
                  <td
                    :style="{ height: virtualPendingPaddingTop, padding: 0, borderBottom: 0 }"
                    colspan="6"
                  ></td>
                </tr>
                <tr
                  v-for="{ data: it } in virtualPending"
                  :key="it.item_id"
                  :data-item-id="it.item_id"
                >
                  <td>
                    <input
                      type="checkbox"
                      class="pd-check"
                      :checked="settings.pendingSelected.has(it.item_id)"
                      @change="toggle(it.item_id)"
                    />
                  </td>
                  <td>
                    <div class="evt-title">{{ newFileOf(it).name || '(unnamed)' }}</div>
                    <div class="evt-path">{{ newFileOf(it).path || '' }}</div>
                    <div class="evt-meta">
                      <template v-if="newFileOf(it).size">
                        <span>{{ formatBytes(newFileOf(it).size) }}</span>
                        <span class="pip">·</span>
                      </template>
                      <template v-if="newFileOf(it).quality_score != null">
                        <span
                          >评分 <b>{{ scoreText(newFileOf(it).quality_score) }}</b></span
                        >
                      </template>
                    </div>
                  </td>
                  <td>
                    <template v-if="existingFilesOf(it).length">
                      <div class="evt-title" style="font-weight: 500">
                        {{ existingFilesOf(it)[0].name || '' }}
                      </div>
                      <div class="evt-path">{{ existingFilesOf(it)[0].path || '' }}</div>
                      <div class="evt-meta">
                        <template v-if="existingFilesOf(it)[0].size">
                          <span>{{ formatBytes(existingFilesOf(it)[0].size) }}</span>
                          <span class="pip">·</span>
                        </template>
                        <template v-if="existingFilesOf(it)[0].quality_score != null">
                          <span
                            >评分 <b>{{ scoreText(existingFilesOf(it)[0].quality_score) }}</b></span
                          >
                        </template>
                        <template v-if="existingFilesOf(it).length > 1">
                          <span class="pip">·</span>
                          <span>+{{ existingFilesOf(it).length - 1 }}</span>
                        </template>
                      </div>
                    </template>
                    <span v-else class="muted">--</span>
                  </td>
                  <td>
                    <span class="chip" :class="{ success: matchTypeOf(it) === 'exact' }">{{
                      matchTypeOf(it)
                    }}</span>
                    <div
                      v-if="similarityOf(it) != null"
                      class="muted"
                      style="font-size: 11px; margin-top: 4px"
                    >
                      {{ ((similarityOf(it) as number) * 100).toFixed(0) }}%
                    </div>
                  </td>
                  <td>
                    <span class="muted">{{ formatDateTime(tsOf(it)) }}</span>
                  </td>
                  <td class="dt-row-actions">
                    <button
                      class="btn btn-secondary btn-xs"
                      type="button"
                      data-act="approve"
                      @click="singleAction(it, 'approve')"
                    >
                      确认
                    </button>
                    <button
                      class="btn btn-ghost btn-xs"
                      type="button"
                      data-act="reject"
                      @click="singleAction(it, 'reject')"
                    >
                      拒绝
                    </button>
                  </td>
                </tr>
                <tr
                  v-if="virtualPendingPaddingBottom !== '0px'"
                  class="virtual-spacer"
                  aria-hidden="true"
                >
                  <td
                    :style="{ height: virtualPendingPaddingBottom, padding: 0, borderBottom: 0 }"
                    colspan="6"
                  ></td>
                </tr>
              </tbody>
            </table>
          </template>
        </div>
        <div class="dedup-pager" id="pd-pager">
          <template v-if="settings.pending.total > 0">
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              data-act="prev"
              :disabled="settings.pending.page <= 1"
              @click="setPage(settings.pending.page - 1)"
            >
              上一页
            </button>
            <span class="pager-info">
              {{ settings.pending.page }} / {{ totalPages }} · 共
              {{ formatNumber(settings.pending.total) }}
            </span>
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              data-act="next"
              :disabled="settings.pending.page >= totalPages"
              @click="setPage(settings.pending.page + 1)"
            >
              下一页
            </button>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>
