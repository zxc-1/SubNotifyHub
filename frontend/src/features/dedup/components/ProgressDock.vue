<script setup lang="ts">
// features/dedup/components/ProgressDock.vue —— 扫描/清理进度浮岛（右下）
// 旧版蓝本：static/admin_dedup/src/components/progressDock.js

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useDedupStore } from '../store'
import { useToast } from '@/composables/useToast'
import { formatNumber, isScanIndeterminate, scanProgress } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { scan } = storeToRefs(store)

const ACTIVE_SCAN_STATES = new Set(['pending', 'queued', 'running', 'paused'])

const running = computed(() => ACTIVE_SCAN_STATES.has(String(scan.value.status)))
const indeterminate = computed(() => isScanIndeterminate(scan.value as never))
const progress = computed(() => scanProgress(scan.value as never))
const progressLabel = computed(() => (indeterminate.value ? '采集中…' : `${progress.value.toFixed(1)}%`))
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
    <div class="legacy-page legacy-page-dedup progress-dock-portal">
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
            <span class="title-text">{{ indeterminate ? '采集中' : '扫描中' }}</span>
          </div>
        </div>
        <div class="progress-dock-body">
          <div class="progress-dock-line">
            <span class="left">已扫 {{ formatNumber(scan.scanned) }}</span>
            <span class="right">{{ progressLabel }}</span>
          </div>
          <div class="progress-dock-bar" :class="{ indeterminate }">
            <i :style="indeterminate ? undefined : { transform: `scaleX(${progress / 100})` }" />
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

<style scoped>
/* 扫描/清理进度浮岛（右下）（原 dedup.css dock 段迁入，去 .legacy-page-dedup 前缀）。
   经 Teleport 到 body 但自带 .legacy-page-dedup 根,--dedup-dock-w 等变量继承正常;
   syncPulse keyframes 与 reduced-transparency 降级横切层保留在 dedup.css 全局层。 */
.progress-dock-portal {
  position: fixed;
  inset: 0;
  /* fixed 容器自成层叠上下文：z-index 必须加在容器上，否则网格海报会画在浮岛上面 */
  z-index: var(--z-dock);
  pointer-events: none;
}
.progress-dock {
  position: fixed;
  right: 24px;
  bottom: 24px;
  width: var(--dedup-dock-w);
  max-width: calc(100vw - 48px);
  background: var(--glass-bg-strong);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  z-index: var(--z-dock);
  transform: translateY(120%);
  opacity: 0;
  transition:
    transform 260ms var(--easing),
    opacity 220ms var(--easing);
  overflow: hidden;
  pointer-events: auto;
}
.progress-dock.show {
  transform: translateY(0);
  opacity: 1;
}
.progress-dock-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid var(--border);
}
.progress-dock-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
}
.progress-dock-title .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 8px var(--accent-glow);
  animation: syncPulse 1.4s ease-in-out infinite;
}
.progress-dock-body {
  padding: 14px 16px;
}
.progress-dock-line {
  display: flex;
  justify-content: space-between;
  font-size: var(--fs-sm);
  color: var(--muted);
  margin-bottom: 8px;
}
.progress-dock-bar {
  height: 6px;
  border-radius: 3px;
  background: rgba(255, 255, 255, 0.08);
  overflow: hidden;
}
.progress-dock-bar > i {
  display: block;
  height: 100%;
  width: 100%;
  transform-origin: left center;
  transform: scaleX(0);
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  transition: transform 320ms var(--easing);
}
.progress-dock-bar.indeterminate > i {
  width: 42%;
  transform: translateX(-110%);
  animation: dockIndeterminate 1.35s ease-in-out infinite;
}
.progress-dock-meta {
  margin-top: 10px;
  font-size: var(--fs-sm);
  color: var(--faint);
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.progress-dock-actions {
  display: flex;
  gap: 8px;
  padding: 0 16px 14px;
}
@media (max-width: 768px) {
  .progress-dock {
    right: 12px;
    bottom: 12px;
    width: calc(100vw - 24px);
  }
}
@keyframes dockIndeterminate {
  0% {
    transform: translateX(-110%);
  }
  55% {
    transform: translateX(170%);
  }
  100% {
    transform: translateX(170%);
  }
}
@media (prefers-reduced-motion: reduce) {
  .progress-dock-bar.indeterminate > i {
    transform: translateX(0);
    animation: none;
  }
}
</style>
