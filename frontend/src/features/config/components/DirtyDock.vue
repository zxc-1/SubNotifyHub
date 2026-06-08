<script setup lang="ts">
// features/config/components/DirtyDock.vue —— 右下浮动未保存抽屉
// 旧版蓝本：templates/pages/admin_config.html #dirtyDock + static/admin_config/src/styles/dock.css
// 区块：.dirty-dock[.is-visible] > .dirty-dock-count(<b/>项未保存) + 3 btn (查看变更/放弃/保存)
// 点击「保存」会先弹 DiffModal 预览所有变更，确认后再真正提交。

import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfigStore } from '../store'
import DiffModal from './DiffModal.vue'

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
  if (r.ok) toast.success(`已保存 ${count} 处变更`)
  else toast.error(`保存失败：${r.detail ?? ''}`)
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
      <svg
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <path d="M5 13l4 4L19 7" />
      </svg>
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
