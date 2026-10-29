<script setup lang="ts">
// features/config/components/DirtyDock.vue —— 右下浮动未保存抽屉
// 旧版蓝本：templates/pages/admin_config.html #dirtyDock + static/admin_config/src/styles/dock.css
// 区块：.dirty-dock[.is-visible] > .dirty-dock-count(<b/>项未保存) + 3 btn (查看变更/放弃/保存)
// 点击「保存」会先弹 DiffModal 预览所有变更，确认后再真正提交。

import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfigStore } from '../store'
import { describeRestartKeys } from '../restartNotice'
import DiffModal from './DiffModal.vue'
import Icon from '@/components/Icon.vue'

const emit = defineEmits<{ discard: [] }>()

const store = useConfigStore()
const toast = useToast()
const { dirtyCount, saving, isDirty } = storeToRefs(store)

const previewOpen = ref(false)

function openPreview(): void {
  if (!isDirty.value || saving.value) return
  previewOpen.value = true
}

async function confirmSave(): Promise<void> {
  if (!isDirty.value || saving.value) return
  const count = dirtyCount.value
  const r = await store.saveConfig()
  previewOpen.value = false
  if (!r.ok) {
    toast.error(`保存失败：${r.detail ?? ''}`)
    return
  }
  const notice = describeRestartKeys(r.restartKeys ?? [])
  if (!notice) {
    toast.success(`已保存 ${count} 处变更`)
    return
  }
  // 这类提示停留久一点，免得没看清就消失
  const text = `已保存 ${count} 处变更；${notice.text}`
  if (notice.needsRestart) toast.warn(text, { duration: 8000 })
  else toast.info(text, { duration: 8000 })
}

function onDiscard(): void {
  if (!isDirty.value) return
  emit('discard')
}

function onSaveClick(): void {
  openPreview()
}
</script>

<template>
  <div
    class="dirty-dock"
    id="dirtyDock"
    role="region"
    aria-label="未保存变更"
    :class="{ 'is-visible': isDirty }"
  >
    <span class="dirty-dock-count">
      <b id="dirtyCount">{{ dirtyCount }}</b
      >项未保存
    </span>
    <button
      class="btn btn-sm btn-ghost"
      type="button"
      data-action="open-diff"
      :disabled="saving"
      @click="openPreview"
    >
      <svg
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <path d="M9 6L6 9l3 3" />
        <path d="M15 18l3-3-3-3" />
        <path d="M6 9h12" />
        <path d="M18 15H6" />
      </svg>
      查看变更
    </button>
    <button
      class="btn btn-sm btn-danger-ghost"
      type="button"
      data-action="discard"
      :disabled="saving"
      @click="onDiscard"
    >
      放弃
    </button>
    <button
      class="btn btn-sm btn-primary"
      type="button"
      data-action="save-config"
      :disabled="saving"
      @click="onSaveClick"
    >
      <Icon name="check" />
      {{ saving ? '保存中…' : '保存' }}
    </button>
  </div>
  <DiffModal
    :open="previewOpen"
    :saving="saving"
    @close="previewOpen = false"
    @confirm="confirmSave"
  />
</template>

<style scoped>
/* 右下浮动未保存抽屉（原 config.css dock 段迁入，去掉 .legacy-page-config 前缀） */
.dirty-dock {
  position: fixed;
  right: max(24px, env(safe-area-inset-right));
  bottom: max(24px, env(safe-area-inset-bottom));
  z-index: var(--z-dock);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  background: var(--glass-bg-strong);
  backdrop-filter: blur(20px) saturate(1.4);
  -webkit-backdrop-filter: blur(20px) saturate(1.4);
  border: 1px solid var(--border-strong);
  border-radius: 14px;
  box-shadow: var(--shadow-lg);
  transform: translateY(120%);
  opacity: 0;
  pointer-events: none;
  transition:
    transform var(--motion) var(--easing),
    opacity var(--motion) var(--easing);
}
.dirty-dock.is-visible {
  transform: translateY(0);
  opacity: 1;
  pointer-events: auto;
}
.dirty-dock-count {
  font-size: var(--fs-base);
  color: var(--muted);
  padding-right: 6px;
  border-right: 1px solid var(--border);
  margin-right: 4px;
  white-space: nowrap;
}
.dirty-dock-count b {
  color: var(--accent-text);
  font-weight: 700;
  font-size: var(--fs-lg);
  margin-right: 4px;
}
@media (max-width: 720px) {
  .dirty-dock {
    left: max(12px, env(safe-area-inset-left));
    right: max(12px, env(safe-area-inset-right));
    bottom: max(12px, env(safe-area-inset-bottom));
    justify-content: stretch;
  }
  .dirty-dock-count {
    flex: 1;
  }
}
</style>
