<script setup lang="ts">
// features/dedup/components/ProgressDock.vue —— 扫描/清理进度浮岛（右下）
// 旧版蓝本：static/admin_dedup/src/components/progressDock.js

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useDedupStore } from '../store'
import { useToast } from '@/composables/useToast'
import { formatNumber, scanProgress } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { scan } = storeToRefs(store)

const running = computed(
  () => scan.value.status === 'running' || scan.value.status === 'queued',
)
const progress = computed(() => scanProgress(scan.value as never))
const progressLabel = computed(() => `${progress.value.toFixed(1)}%`)
const showDock = computed(() => running.value)

async function onCancel(): Promise<void> {
  try {
    await store.cancelScan()
    toast.info('已请求取消扫描')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '取消失败')
  }
}
</script>

<template>
  <Teleport to="body">
    <div class="legacy-page legacy-page-dedup">
      <div
        v-if="showDock"
        id="progressDock"
        class="progress-dock show"
        role="status"
        aria-live="polite"
      >
        <div class="progress-dock-header">
          <div class="progress-dock-title">
            <span class="dot" />
            <span class="title-text">扫描中</span>
          </div>
        </div>
        <div class="progress-dock-body">
          <div class="progress-dock-line">
            <span class="left">已扫 {{ formatNumber(scan.scanned) }}</span>
            <span class="right">{{ progressLabel }}</span>
          </div>
          <div class="progress-dock-bar">
            <i :style="{ width: progress + '%' }" />
          </div>
          <div class="progress-dock-meta" :title="scan.current_path">
            {{ scan.current_path || '准备中…' }}
          </div>
        </div>
        <div class="progress-dock-actions">
          <button class="btn btn-danger btn-sm" type="button" @click="onCancel">取消</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
