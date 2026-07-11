<script setup lang="ts">
// features/crawler/components/ImportDock.vue —— NSFW 数据导入进度浮岛（右下，全局）
// 蓝本：features/dedup/components/ProgressDock.vue。状态全部来自 crawler store（单一真源），
// 不持任何本地 job/轮询状态：切页/关 modal 后导入仍在 store 里跑，dock 跨页保持可见。
// 显隐由 store.importActive 驱动（previewing/submitting/polling 即展示）。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useCrawlerStore } from '../store'

const store = useCrawlerStore()
const { importState } = storeToRefs(store)

const showDock = computed(() => store.importActive)

// 上传阶段（job 未建）用上传百分比；job 已建用行进度百分比。
const uploading = computed(() => importState.value.status === 'previewing' && importState.value.job === null)
const pct = computed<number | null>(() => (uploading.value ? store.importUploadPct : store.importJobPct))
const indeterminate = computed(() => pct.value === null)

const titleText = computed(() => {
  const s = importState.value.status
  if (s === 'submitting') return '提交中'
  if (uploading.value) return '上传中'
  return '导入中'
})

// 阶段文案：与 modal 一致。
const phaseLabel = computed(() => {
  if (uploading.value) return '正在上传源文件…'
  const j = importState.value.job
  if (!j || j.status === 'queued' || !j.phase) return '已提交，等待导入 worker…'
  if (j.phase === 'reading') return '正在读取'
  if (j.phase === 'analyzing') return '正在分析'
  if (j.phase === 'backup') return '正在备份'
  if (j.phase === 'committing') return '正在写入'
  return '处理中…'
})

const pctLabel = computed(() => (indeterminate.value ? '处理中…' : `${pct.value}%`))

const rowsLabel = computed(() => {
  const j = importState.value.job
  if (uploading.value || !j || !j.total_rows) return ''
  return `${j.progress_rows} / ${j.total_rows} 行`
})
</script>

<template>
  <Teleport to="body">
    <div class="legacy-page legacy-page-crawler">
      <div
        v-if="showDock"
        id="importDock"
        class="progress-dock show"
        role="status"
        aria-live="polite"
        data-test="import-dock"
      >
        <div class="progress-dock-header">
          <div class="progress-dock-title">
            <span class="dot" />
            <span class="title-text">{{ titleText }}</span>
          </div>
        </div>
        <div class="progress-dock-body">
          <div class="progress-dock-line">
            <span class="left">{{ phaseLabel }}</span>
            <span class="right">{{ pctLabel }}</span>
          </div>
          <div class="progress-dock-bar" :class="{ indeterminate }">
            <i :style="indeterminate ? undefined : { transform: `scaleX(${(pct ?? 0) / 100})` }" />
          </div>
          <div v-if="rowsLabel" class="progress-dock-meta">{{ rowsLabel }}</div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 视觉对齐 dedup ProgressDock（右下浮岛）；变量取自全局 tokens。 */
.progress-dock {
  position: fixed;
  right: 24px;
  bottom: 24px;
  width: 320px;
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
  animation: importDockPulse 1.4s ease-in-out infinite;
}
.progress-dock-body {
  padding: 14px 16px;
}
.progress-dock-line {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: var(--fs-sm);
  color: var(--muted);
  margin-bottom: 8px;
}
.progress-dock-line .left {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.progress-dock-line .right {
  flex: none;
  font-variant-numeric: tabular-nums;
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
  animation: importDockIndeterminate 1.35s ease-in-out infinite;
}
.progress-dock-meta {
  margin-top: 10px;
  font-size: var(--fs-sm);
  color: var(--faint);
  font-variant-numeric: tabular-nums;
}
@media (max-width: 768px) {
  .progress-dock {
    right: 12px;
    bottom: 12px;
    width: calc(100vw - 24px);
  }
}
@keyframes importDockIndeterminate {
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
@keyframes importDockPulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.5;
    transform: scale(0.82);
  }
}
@media (prefers-reduced-motion: reduce) {
  .progress-dock-bar.indeterminate > i {
    transform: translateX(0);
    animation: none;
  }
  .progress-dock-title .dot {
    animation: none;
  }
}
</style>
