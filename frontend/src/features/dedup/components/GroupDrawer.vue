<script setup lang="ts">
// features/dedup/components/GroupDrawer.vue —— 重复组详情抽屉
// 旧版蓝本：static/admin_dedup/src/pages/duplicates/groupDrawer.js
//
// 抽屉外壳复用通用 Drawer 基座，本组件仅注入重复组私有内容（汇总块 / 文件行 / 操作栏）。
// 文件行等私有样式留在本组件 scoped 里（slot 内容保留本组件 data-v）。

import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import Drawer from '@/components/Drawer.vue'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDedupStore } from '../store'
import type { GroupFile } from '../api'
import { formatBytes, formatNumber, matchTypeLabel } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { drawer } = storeToRefs(store)

const drawerTitle = computed(
  () =>
    detail.value?.representative_title ||
    (drawer.value.groupId ? `重复组 ${drawer.value.groupId.slice(0, 8)}` : '详情'),
)

const detail = computed(() => drawer.value.detail)
const files = computed<GroupFile[]>(() => (detail.value?.files ?? []) as GroupFile[])
const selectedCount = computed(() => drawer.value.selected.size)
const recommendedId = computed(() => detail.value?.recommended_file_id ?? '')
const currentTaskId = computed(() => store.groups.task_id || store.scan.task_id || undefined)
const reclaimable = computed(() => {
  const d = detail.value as { reclaimable_size?: number; total_size?: number } | null
  if (!d) return 0
  return typeof d.reclaimable_size === 'number' ? d.reclaimable_size : d.total_size || 0
})

const busy = ref(false)

function isSelected(fid: string): boolean {
  return drawer.value.selected.has(fid)
}
function isRecommended(f: GroupFile): boolean {
  if (f.is_recommended) return true
  return !!recommendedId.value && f.file_id === recommendedId.value
}
function fileMetaParts(f: GroupFile): string[] {
  const arr: string[] = []
  if (f.resolution) arr.push(String(f.resolution))
  if (f.codec) arr.push(String(f.codec))
  if (f.audio_format) arr.push(String(f.audio_format))
  if (f.subtitle_type) arr.push('字幕: ' + String(f.subtitle_type))
  if (f.hdr_type) arr.push('HDR: ' + String(f.hdr_type))
  if (f.release_group) arr.push('@' + String(f.release_group))
  return arr
}

function onToggle(fid: string): void {
  store.toggleSelect(fid)
}

async function reloadCurrent(): Promise<void> {
  if (drawer.value.groupId) {
    await store.openGroup(drawer.value.groupId)
    await store.loadGroups()
  }
}

async function onRecommend(fid: string): Promise<void> {
  busy.value = true
  try {
    await store.api.files.recommend(fid, currentTaskId.value)
    toast.success('已设为推荐')
    await reloadCurrent()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '操作失败')
  } finally {
    busy.value = false
  }
}

async function onCleanFile(fid: string): Promise<void> {
  const ok = await confirm({
    title: '清理该文件？',
    message: '将移入回收站；如需移动到指定目录，请使用带目标目录的清理流程。',
    okText: '清理',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  try {
    await store.cleanFiles([fid])
    toast.success('已清理 1 个文件')
    await reloadCurrent()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '清理失败')
  } finally {
    busy.value = false
  }
}

async function onExport(): Promise<void> {
  toast.info('导出功能正在迁移中')
}

async function onCleanSelected(): Promise<void> {
  if (selectedCount.value === 0) {
    toast.info('请先勾选文件')
    return
  }
  const ok = await confirm({
    title: `清理选中 ${selectedCount.value} 个文件？`,
    message: '将移入回收站；如需移动到指定目录，请使用带目标目录的清理流程。',
    okText: '清理',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  try {
    const r = await store.cleanSelected()
    if (r.ok) toast.success('清理成功')
    else toast.error(`清理失败：${r.detail ?? ''}`)
  } finally {
    busy.value = false
  }
}

async function onCleanRecommended(): Promise<void> {
  const rid = recommendedId.value
  if (!rid) {
    toast.info('该组没有推荐保留项，请先指定')
    return
  }
  const targets = files.value.filter((f) => f.file_id !== rid).map((f) => f.file_id)
  if (!targets.length) {
    toast.info('没有可清理的非推荐项')
    return
  }
  const ok = await confirm({
    title: `按推荐清理？将处理 ${targets.length} 个文件`,
    message: '保留推荐项，其余移入回收站。',
    okText: '执行清理',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  try {
    await store.cleanFiles(targets)
    toast.success(`已发起清理 ${targets.length} 个文件`)
    await reloadCurrent()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '清理失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Drawer
    :open="drawer.open"
    :title="drawerTitle"
    mobile="fullscreen"
    :dismissible="!busy"
    @close="store.closeDrawer()"
  >
    <template v-if="drawer.loading">
      <div class="empty-state"><p>加载中…</p></div>
    </template>
    <template v-else-if="drawer.error">
      <div class="empty-state">
        <h3>加载失败</h3>
        <p>{{ drawer.error }}</p>
      </div>
    </template>
    <template v-else-if="detail">
      <div class="dedup-drawer-summary">
        <div>
          <b>{{ detail.representative_title || '(未命名)' }}</b>
        </div>
        <div>
          共 <b>{{ formatNumber(detail.file_count || 0) }}</b> 个文件 · 总
          <b>{{ formatBytes(detail.total_size) }}</b> · 可释
          <b>{{ formatBytes(reclaimable) }}</b>
        </div>
        <div v-if="detail.match_type">匹配方式：<b>{{ matchTypeLabel(detail.match_type) }}</b></div>
      </div>

      <div
        v-for="f in files"
        :key="f.file_id"
        class="dedup-file-row"
        :class="{ recommended: isRecommended(f) }"
        :data-file-id="f.file_id"
      >
        <label class="form-check" style="margin-top: 2px">
          <input
            type="checkbox"
            class="file-check"
            :checked="isSelected(f.file_id)"
            @change="onToggle(f.file_id)"
          />
        </label>
        <div class="file-main">
          <div class="file-name">
            <span v-if="isRecommended(f)" class="chip accent" style="margin-right: 6px">
              ★ 推荐保留
            </span>
            {{ f.title || f.path || f.file_id }}
          </div>
          <div class="file-path" :title="f.path || ''">{{ f.path || '' }}</div>
          <div class="file-meta">
            <span>{{ formatBytes(f.size) }}</span>
            <template v-if="f.quality_score != null">
              <span class="pip">·</span>
              <span>评分 <b>{{ f.quality_score }}</b></span>
            </template>
            <template v-for="(m, i) in fileMetaParts(f)" :key="`m-${f.file_id}-${i}`">
              <span class="pip">·</span>
              <span>{{ m }}</span>
            </template>
            <template v-if="f.source">
              <span class="pip">·</span>
              <span>{{ f.source }}</span>
            </template>
          </div>
        </div>
        <div class="file-actions">
          <button
            v-if="!isRecommended(f)"
            type="button"
            class="btn btn-secondary btn-xs"
            :disabled="busy"
            @click="onRecommend(f.file_id)"
          >
            设为推荐
          </button>
          <button
            v-if="!isRecommended(f)"
            type="button"
            class="btn btn-danger btn-xs"
            :disabled="busy"
            @click="onCleanFile(f.file_id)"
          >
            清理
          </button>
        </div>
      </div>
    </template>
    <template v-else>
      <div class="empty-state"><p>无数据</p></div>
    </template>

    <template #footer>
      <div class="dedup-drawer-action-bar">
        <div class="row">
          <button type="button" class="btn btn-secondary btn-sm" :disabled="busy" @click="onExport">
            导出
          </button>
          <button
            type="button"
            class="btn btn-danger btn-sm"
            :disabled="busy || !selectedCount"
            @click="onCleanSelected"
          >
            清理选中
          </button>
          <button
            type="button"
            class="btn btn-primary btn-sm"
            :disabled="busy"
            @click="onCleanRecommended"
          >
            按推荐清理
          </button>
        </div>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
/* 抽屉外壳（滑入/遮罩/头尾/a11y）已统一到 @/components/Drawer.vue；
   这里只留 dedup 私有内容样式：组摘要块、文件行、底部操作栏。
   slot 内容保留本组件 data-v，样式命中正常。 */
.dedup-drawer-summary {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 14px;
  background: rgba(255, 255, 255, 0.03);
  border-radius: var(--radius-sm);
  margin-bottom: 14px;
  font-size: var(--fs-base);
  color: var(--muted);
}
:root[data-theme='light'] .dedup-drawer-summary {
  background: rgba(15, 23, 42, 0.03);
}
.dedup-drawer-summary b {
  color: var(--text);
  font-weight: 600;
}
.dedup-file-row {
  position: relative;
  display: grid;
  /* minmax(0, 1fr)：栅格轨道默认 min-width:auto 会取内容宽度，长路径(nowrap)会把轨道
     撑破抽屉；锁到 0 才能让下方 .file-name / .file-path 的省略号真正生效。 */
  grid-template-columns: 28px minmax(0, 1fr) auto;
  align-items: start;
  gap: 10px;
  padding: 12px 14px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  margin-bottom: 8px;
  font-size: var(--fs-base);
}
.dedup-file-row.recommended {
  border-color: color-mix(in srgb, var(--accent) 50%, transparent);
  box-shadow: inset 0 2px 0 0 var(--accent);
}
.dedup-file-row .file-main {
  /* 与轨道 minmax(0,1fr) 配套：栅格子项默认 min-width:auto，不归零则内部 nowrap
     文本仍会把本列撑宽。 */
  min-width: 0;
}
.dedup-file-row .file-name {
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dedup-file-row .file-path {
  font-size: var(--fs-sm);
  color: var(--faint);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  overflow-wrap: anywhere;
  word-break: break-word;
  margin-top: 2px;
}
.dedup-file-row .file-meta {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--muted);
  font-size: var(--fs-sm);
}
.dedup-file-row .file-meta .pip {
  color: var(--faint);
}
.dedup-file-row .file-actions {
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: stretch;
}
.dedup-file-row .file-actions .btn-xs {
  min-width: 64px;
}
.dedup-drawer-action-bar {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}
.dedup-drawer-action-bar .row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
</style>
