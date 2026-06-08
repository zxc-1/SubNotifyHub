<script setup lang="ts">
// features/dedup/components/WhitelistTable.vue —— 白名单：分页表格 + 新增弹窗 + 删除
// 旧版蓝本：static/admin_dedup/src/pages/settings/whitelistTable.js

import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDedupStore } from '../store'
import type { WhitelistItem } from '../api'
import { formatDateTime, formatNumber } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { settings } = storeToRefs(store)

const modalOpen = ref(false)
const modalKind = ref<'file' | 'directory'>('file')
const inputPath = ref('')
const inputReason = ref('')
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
  modalOpen.value = true
}

async function onSubmit(): Promise<void> {
  const path = inputPath.value.trim()
  const reason = inputReason.value.trim()
  if (!path) {
    toast.error('请填写路径')
    return
  }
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
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
          </svg>
          <span>白名单</span>
        </div>
        <div class="dedup-card-actions">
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
        </div>
      </div>
      <div class="dedup-card-body" style="padding: 0">
        <div class="wl-table-wrap" id="wl-table-wrap">
          <template v-if="!settings.whitelist.items.length && !settings.whitelist.loading">
            <div class="empty-state">
              <h3>白名单为空</h3>
              <p>从重复组抽屉的「加白」按钮可快速添加</p>
            </div>
          </template>
          <template v-else>
            <table class="dt-table">
              <thead>
                <tr>
                  <th style="width: 60px">类型</th>
                  <th>路径</th>
                  <th style="width: 140px">添加于</th>
                  <th>原因</th>
                  <th style="width: 60px"></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="it in settings.whitelist.items" :key="it.item_id">
                  <td>
                    <span class="chip" :class="{ info: kindOf(it) === 'directory' }">
                      {{ kindOf(it) === 'directory' ? '目录' : '文件' }}
                    </span>
                  </td>
                  <td>
                    <code style="font-family: ui-monospace, Menlo, monospace; font-size: 12px">{{
                      pathOf(it)
                    }}</code>
                  </td>
                  <td>{{ it.added_at ? formatDateTime(it.added_at) : '' }}</td>
                  <td>{{ reasonOf(it) }}</td>
                  <td class="dt-row-actions">
                    <button
                      class="btn btn-ghost btn-xs"
                      type="button"
                      data-act="remove"
                      aria-label="删除"
                      @click="onDelete(it.item_id)"
                    >
                      删除
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </template>
        </div>
        <div class="dedup-pager" id="wl-pager">
          <template v-if="settings.whitelist.total > 0">
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              data-act="prev"
              :disabled="settings.whitelist.page <= 1"
              @click="setPage(settings.whitelist.page - 1)"
            >
              上一页
            </button>
            <span class="pager-info">
              {{ settings.whitelist.page }} / {{ totalPages }} · 共
              {{ formatNumber(settings.whitelist.total) }}
            </span>
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              data-act="next"
              :disabled="settings.whitelist.page >= totalPages"
              @click="setPage(settings.whitelist.page + 1)"
            >
              下一页
            </button>
          </template>
        </div>
      </div>
    </div>

    <div
      v-if="modalOpen"
      id="wl-add-modal"
      class="modal-overlay open"
      @click.self="modalOpen = false"
    >
      <div class="modal modal-md" role="dialog" aria-modal="true">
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
            <label class="form-label">路径</label>
            <input
              v-model="inputPath"
              type="text"
              class="form-input code"
              id="wl-add-path"
              placeholder="/媒体/电影/My Title.mkv"
              autocomplete="off"
              spellcheck="false"
              autocapitalize="off"
            />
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
