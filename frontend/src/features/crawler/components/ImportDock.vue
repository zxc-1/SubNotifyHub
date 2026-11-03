<script setup lang="ts">
// features/crawler/components/ImportDock.vue —— NSFW 数据导入进度浮岛（右下，全局）
// 蓝本：features/dedup/components/ProgressDock.vue。状态全部来自 crawler store（单一真源），
// 不持任何本地 job/轮询状态：切页/关 modal 后导入仍在 store 里跑，dock 跨页保持可见。
// 显隐由 store.importActive 驱动（previewing/submitting/polling 即展示）。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useCrawlerStore } from '../store'

const store = useCrawlerStore()
const { importState } = storeToRefs(store)

// 每秒走动的时钟：apply 期间（尤其 backup/committing 无逐行进度）让「已用时」持续跳动，
// 给用户「还在跑」的确定感。终态冻结在 endedAt，不再走动。
const now = ref(Date.now())
let _tick: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  void store.refreshActiveImport()
  _tick = setInterval(() => {
    now.value = Date.now()
  }, 1000)
})
onBeforeUnmount(() => {
  if (_tick) clearInterval(_tick)
  _tick = null
})

const showDock = computed(() => store.importActive)

// 终态：apply 完成/失败。dock 常驻显示结果，由用户手动收起（见设计：终态不再瞬时消失）。
const isDone = computed(() => importState.value.status === 'done')
const isError = computed(() => importState.value.status === 'applyError')
const isTerminal = computed(() => isDone.value || isError.value)

// 上传阶段（job 未建）用上传百分比；job 已建用行进度百分比。
const uploading = computed(() => importState.value.status === 'previewing' && importState.value.job === null)
const pct = computed<number | null>(() => (uploading.value ? store.importUploadPct : store.importJobPct))
const indeterminate = computed(() => pct.value === null)

const titleText = computed(() => {
  if (isDone.value) return '导入完成'
  if (isError.value) return '导入失败'
  const s = importState.value.status
  if (s === 'submitting') return '提交中'
  if (uploading.value) return '上传中'
  return '导入中'
})

// 阶段文案：与 modal 一致。committing/backup 无逐行进度，补一句「大库需数十秒」降低焦虑。
const phaseLabel = computed(() => {
  if (uploading.value) return '正在上传源文件…'
  const j = importState.value.job
  if (!j || j.status === 'queued' || !j.phase) return '已提交，等待导入 worker…'
  if (j.phase === 'reading') return '正在读取源文件'
  if (j.phase === 'analyzing') return '正在分析'
  if (j.phase === 'backup') return '正在备份现有库，大库需数十秒'
  if (j.phase === 'committing') return '正在写入，大库需数十秒，请勿关闭页面'
  return '处理中…'
})

const pctLabel = computed(() => (indeterminate.value ? '处理中…' : `${pct.value}%`))

const rowsLabel = computed(() => {
  const j = importState.value.job
  if (uploading.value || !j || !j.total_rows) return ''
  return `${j.progress_rows} / ${j.total_rows} 行`
})

// 已用时：runing 期间取 now-startedAt 持续走动；终态取 endedAt-startedAt 冻结。
function fmtElapsed(ms: number): string {
  const sec = Math.max(0, Math.floor(ms / 1000))
  if (sec < 60) return `${sec} 秒`
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${m} 分 ${s} 秒`
}
const elapsedLabel = computed<string>(() => {
  const started = importState.value.startedAt
  if (!started) return ''
  const end = importState.value.endedAt ?? now.value
  return fmtElapsed(end - started)
})

// 终态结果统计（done）：新增/更新/跳过。
const resultStats = computed(() => {
  const r = importState.value.applyResult
  if (!r) return []
  return [
    { key: 'insert', label: '新增', value: r.insert_rows },
    { key: 'update', label: '更新', value: r.update_rows },
    { key: 'skip', label: '跳过', value: r.skip_rows },
  ]
})

const errorText = computed(() => importState.value.errorMessage || '未知错误')

function onDismiss(): void {
  store.dismissImportDock()
}
</script>

<template>
  <Teleport to="body">
    <div class="legacy-page legacy-page-crawler progress-dock-portal">
      <div
        v-if="showDock"
        id="importDock"
        class="progress-dock show"
        :class="{ 'is-done': isDone, 'is-error': isError }"
        role="status"
        aria-live="polite"
        data-test="import-dock"
      >
        <div class="progress-dock-header">
          <div class="progress-dock-title">
            <span v-if="isDone" class="term-icon term-ok" aria-hidden="true">✓</span>
            <span v-else-if="isError" class="term-icon term-err" aria-hidden="true">!</span>
            <span v-else class="dot" />
            <span class="title-text">{{ titleText }}</span>
          </div>
          <button
            v-if="isTerminal"
            type="button"
            class="dock-dismiss"
            aria-label="关闭"
            data-test="import-dock-dismiss"
            @click="onDismiss"
          >
            ✕
          </button>
        </div>

        <!-- 终态：完成，展示结果统计 -->
        <div v-if="isDone" class="progress-dock-body">
          <div class="dock-stats">
            <div v-for="s in resultStats" :key="s.key" class="dock-stat">
              <span class="dock-stat-value">{{ s.value }}</span>
              <span class="dock-stat-label">{{ s.label }}</span>
            </div>
          </div>
          <div v-if="elapsedLabel" class="progress-dock-meta" data-test="import-dock-elapsed">
            耗时 {{ elapsedLabel }}
          </div>
        </div>

        <!-- 终态：失败 -->
        <div v-else-if="isError" class="progress-dock-body">
          <div class="dock-error-text">{{ errorText }}</div>
          <div v-if="elapsedLabel" class="progress-dock-meta" data-test="import-dock-elapsed">
            耗时 {{ elapsedLabel }}
          </div>
        </div>

        <!-- 运行中 -->
        <div v-else class="progress-dock-body">
          <div class="progress-dock-line">
            <span class="left">{{ phaseLabel }}</span>
            <span class="right">{{ pctLabel }}</span>
          </div>
          <div class="progress-dock-bar" :class="{ indeterminate }">
            <i :style="indeterminate ? undefined : { transform: `scaleX(${(pct ?? 0) / 100})` }" />
          </div>
          <div class="progress-dock-meta-row">
            <span v-if="rowsLabel" class="progress-dock-meta">{{ rowsLabel }}</span>
            <span v-if="elapsedLabel" class="progress-dock-meta" data-test="import-dock-elapsed">
              已用时 {{ elapsedLabel }}
            </span>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 视觉对齐 dedup ProgressDock（右下浮岛）；变量取自全局 tokens。 */
.progress-dock-portal {
  position: fixed;
  inset: 0;
  pointer-events: none;
  /* fixed 自成层叠上下文，浮岛自身的 z-index 只在层内生效；改密页外壳是 z-index 900 的全屏层，
     门户要压过它（仍低于抽屉 1100 / 弹窗 1200），否则浮岛整个被盖住。 */
  z-index: calc(var(--z-dock, 900) + 1);
}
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
/* 运行中 meta 行：行进度 + 已用时并排（committing 无行进度时只剩已用时）。 */
.progress-dock-meta-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}
.progress-dock-meta-row .progress-dock-meta {
  margin-top: 10px;
}

/* 终态图标（完成 ✓ / 失败 !）：替代进行中的脉冲点。 */
.term-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  font-size: 12px;
  font-weight: 700;
  color: #fff;
  line-height: 1;
}
.term-ok {
  background: var(--state-success);
}
.term-err {
  background: var(--state-error);
}

/* 终态关闭按钮（右上角 ✕）：仅终态渲染，运行中不显示避免误收起。 */
.dock-dismiss {
  border: none;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  font-size: 14px;
  line-height: 1;
  padding: 4px 6px;
  border-radius: var(--radius-sm);
  transition: color var(--motion) var(--easing), background var(--motion) var(--easing);
}
.dock-dismiss:hover {
  color: var(--text);
  background: rgba(255, 255, 255, 0.08);
}

/* 完成结果统计卡：新增/更新/跳过三列。 */
.dock-stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.dock-stat {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 10px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--glass-bg);
}
.dock-stat-value {
  font-size: var(--fs-md);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text);
}
.dock-stat-label {
  font-size: var(--fs-xs);
  color: var(--muted);
}

/* 失败文案 */
.dock-error-text {
  font-size: var(--fs-sm);
  color: var(--state-error);
  word-break: break-word;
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
