<script setup lang="ts">
// features/dedup/components/GroupDrawer.vue —— 重复组详情抽屉
// 旧版蓝本：static/admin_dedup/src/pages/duplicates/groupDrawer.js
//
// 视觉用 legacy CSS：.dedup-drawer + .dedup-drawer-backdrop + .dedup-drawer-header/body/footer + .dedup-file-row。
// 自己 Teleport 到 body，外包 .legacy-page-dedup 让命名空间 CSS 命中。

import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import Icon from '@/components/Icon.vue'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDialogA11y } from '@/composables/useDialogA11y'
import { useDedupStore } from '../store'
import type { GroupFile } from '../api'
import { formatBytes, formatNumber } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { drawer } = storeToRefs(store)

const drawerRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => drawer.value.open,
  container: drawerRef,
  onClose: () => {
    if (!busy.value) store.closeDrawer()
  },
})

const detail = computed(() => drawer.value.detail)
const files = computed<GroupFile[]>(() => (detail.value?.files ?? []) as GroupFile[])
const selectedCount = computed(() => drawer.value.selected.size)
const recommendedId = computed(() => detail.value?.recommended_file_id ?? '')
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

async function onClose(): Promise<void> {
  store.closeDrawer()
}
function onBackdropClick(): void {
  if (!busy.value) store.closeDrawer()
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
    await store.api.files.recommend(fid)
    toast.success('已设为推荐')
    await reloadCurrent()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '操作失败')
  } finally {
    busy.value = false
  }
}

async function onWhitelist(fid: string): Promise<void> {
  busy.value = true
  try {
    await store.api.files.whitelist(fid)
    toast.success('已加入白名单')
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
    await store.api.files.clean(fid)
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

async function onBatchWhitelist(): Promise<void> {
  const ids = Array.from(drawer.value.selected)
  if (!ids.length) {
    toast.info('请先勾选文件')
    return
  }
  busy.value = true
  try {
    let ok = 0
    let fail = 0
    for (const fid of ids) {
      try {
        await store.api.files.whitelist(fid)
        ok += 1
      } catch {
        fail += 1
      }
    }
    if (fail) {
      toast.info(`已加白 ${formatNumber(ok)} 个 · 失败 ${formatNumber(fail)} 个`)
    } else {
      toast.success(`已加白 ${formatNumber(ok)} 个`)
    }
    await reloadCurrent()
  } finally {
    busy.value = false
  }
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
    await store.api.clean.execute({ file_ids: targets })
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
  <Teleport to="body">
    <div class="legacy-page legacy-page-dedup">
      <div class="dedup-drawer-backdrop" :class="{ open: drawer.open }" @click="onBackdropClick" />
      <aside
        ref="drawerRef"
        id="groupDrawer"
        class="dedup-drawer"
        :class="{ open: drawer.open }"
        :aria-hidden="drawer.open ? 'false' : 'true'"
        role="dialog"
        aria-modal="true"
        tabindex="-1"
      >
        <div class="dedup-drawer-header">
          <div class="dedup-drawer-title">
            {{
              detail?.representative_title ||
              (drawer.groupId ? `重复组 ${drawer.groupId.slice(0, 8)}` : '详情')
            }}
          </div>
          <button class="icon-btn" type="button" aria-label="关闭" @click="onClose">
            <Icon name="x" :size="16" />
          </button>
        </div>

        <div class="dedup-drawer-body">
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
              <div v-if="detail.match_type">
                匹配方式：<b>{{ detail.match_type }}</b>
              </div>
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
                <div class="file-path">{{ f.path || '' }}</div>
                <div class="file-meta">
                  <span>{{ formatBytes(f.size) }}</span>
                  <template v-if="f.quality_score != null">
                    <span class="pip">·</span>
                    <span
                      >评分 <b>{{ f.quality_score }}</b></span
                    >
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
                  type="button"
                  class="btn btn-ghost btn-xs"
                  :disabled="busy"
                  @click="onWhitelist(f.file_id)"
                >
                  加白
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
        </div>

        <div class="dedup-drawer-footer">
          <div class="dedup-drawer-action-bar">
            <div class="row">
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :disabled="busy"
                @click="onExport"
              >
                导出
              </button>
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :disabled="busy || !selectedCount"
                @click="onBatchWhitelist"
              >
                白名单选中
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
        </div>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
/* 通用右侧抽屉（原 dedup.css drawer 段 + duplicates 段内 drawer 内容迁入，去 .legacy-page-dedup 前缀）。
   经 Teleport 到 body 但自带 .legacy-page-dedup 根,--dedup-drawer-w 等变量继承正常;
   reduced-transparency 降级横切层保留在 dedup.css 全局层。 */
.dedup-drawer {
  position: fixed;
  top: 0;
  right: 0;
  height: 100dvh;
  width: var(--dedup-drawer-w);
  max-width: 92vw;
  background: var(--glass-bg-strong);
  border-left: 1px solid var(--border-strong);
  box-shadow: var(--shadow-lg);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  z-index: var(--z-drawer);
  transform: translateX(100%);
  transition: transform 260ms var(--easing);
  display: flex;
  flex-direction: column;
}
.dedup-drawer.open {
  transform: translateX(0);
}
.dedup-drawer-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(2px);
  -webkit-backdrop-filter: blur(2px);
  z-index: calc(var(--z-drawer) - 1);
  opacity: 0;
  pointer-events: none;
  transition: opacity 220ms var(--easing);
}
.dedup-drawer-backdrop.open {
  opacity: 1;
  pointer-events: auto;
}
.dedup-drawer-header {
  padding: 18px 22px;
  border-bottom: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}
.dedup-drawer-title {
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  min-width: 0;
}
.dedup-drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 20px 22px;
}
.dedup-drawer-footer {
  padding: 14px 22px;
  border-top: 1px solid var(--border);
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  flex-shrink: 0;
}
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
  grid-template-columns: 28px 1fr auto;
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
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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
@media (max-width: 768px) {
  .dedup-drawer {
    width: 92vw;
  }
}
</style>
