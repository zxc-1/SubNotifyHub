<script setup lang="ts">
// features/dedup/components/ScanProgress.vue —— 扫描进度条（统计行下方内联，替代右下角浮岛）
// 浮岛会被网格海报盖住、也离数据太远；内联后进度和它影响的列表在同一视线里。
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useDedupStore } from '../store'
import { formatNumber, isScanIndeterminate, scanProgress } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { scan } = storeToRefs(store)

// pending / queued / paused 也算「进行中」：浮岛时代的契约，暂停时同样要能看到进度和停止按钮
const ACTIVE_SCAN_STATES = new Set(['pending', 'queued', 'running', 'paused'])
const active = computed(() => ACTIVE_SCAN_STATES.has(String(scan.value.status)))
// total 未知（还在采集文件清单）时用不确定进度条，不显示假百分比
const indeterminate = computed(() => isScanIndeterminate(scan.value as never))
const progress = computed(() => scanProgress(scan.value as never))
const statusText = computed(() => {
  if (scan.value.status === 'paused') return '已暂停'
  return indeterminate.value ? '采集中…' : `正在扫描 · ${progress.value.toFixed(0)}%`
})

async function onStop(): Promise<void> {
  try {
    await store.cancelScan()
    toast.info('已请求停止扫描')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '停止失败')
  }
}
</script>

<template>
  <section v-if="active" class="scan-progress m-card" role="status" aria-live="polite">
    <span class="m-status tone-run">{{ statusText }}</span>
    <span class="sp-path" :title="scan.current_path">{{ scan.current_path || '准备中…' }}</span>
    <span class="sp-count m-num">
      已检查 <b>{{ formatNumber(scan.scanned) }}</b> 个文件 · 发现 <b>{{ formatNumber(scan.found_groups) }}</b> 组
    </span>
    <button type="button" class="m-btn m-btn-ghost m-btn-sm" @click="onStop">停止</button>
    <div class="sp-track" :class="{ indeterminate }">
      <i :style="indeterminate ? undefined : { transform: `scaleX(${progress / 100})` }" />
    </div>
  </section>
</template>

<style scoped>
.scan-progress {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 8px 16px;
  padding: 12px 16px;
  margin: -6px 0 18px;
  overflow: hidden;
}
/* 角落色晕：数据区保留光感 */
.scan-progress::before {
  content: '';
  position: absolute;
  left: -60px;
  top: -80px;
  width: 280px;
  height: 200px;
  pointer-events: none;
  background: radial-gradient(closest-side, color-mix(in srgb, var(--accent) 14%, transparent), transparent);
}
.scan-progress > * {
  position: relative;
}
.sp-path {
  min-width: 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sp-count {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  white-space: nowrap;
}
.sp-count b {
  font-weight: 600;
  color: var(--m-text);
}
.sp-track {
  grid-column: 1 / -1;
  height: 3px;
  border-radius: 3px;
  overflow: hidden;
  background: var(--m-fill-2);
}
.sp-track i {
  display: block;
  height: 100%;
  transform-origin: left center;
  background: linear-gradient(90deg, var(--accent), var(--accent-2));
  box-shadow: 0 0 12px var(--accent);
  transition: transform var(--motion-slow) var(--easing);
}
.sp-track.indeterminate i {
  width: 30%;
  transform: none;
  animation: sp-indet 1.6s ease-in-out infinite;
}
@keyframes sp-indet {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(340%);
  }
}
@media (prefers-reduced-motion: reduce) {
  .sp-track.indeterminate i {
    animation: none;
    width: 100%;
    opacity: 0.4;
  }
}
@media (max-width: 768px) {
  .scan-progress {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .sp-path {
    grid-column: 1 / -1;
    grid-row: 2;
  }
  .sp-count {
    grid-column: 1 / -1;
  }
}
</style>
