<script setup lang="ts">
// features/crawler/components/ImportDock.vue —— NSFW 数据导入进度浮岛（右下，全局）
// 蓝本：features/dedup/components/ProgressDock.vue。状态全部来自 crawler store（单一真源），
// 不持任何本地 job/轮询状态：切页/关 modal 后导入仍在 store 里跑，dock 跨页保持可见。
// 显隐由 store.importActive 驱动（previewing/submitting/polling 即展示）。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import Icon from '@/components/Icon.vue'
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

// 导入弹窗开着时它自己在显示同一份进度 / 结果，浮岛让开；关掉弹窗后接着显示
const showDock = computed(() => store.importActive && !store.importModalOpen)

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

const rowsLabel = computed(() => {
  const j = importState.value.job
  if (uploading.value || !j || !j.total_rows) return ''
  return `${j.progress_rows.toLocaleString('zh-CN')} / ${j.total_rows.toLocaleString('zh-CN')} 行`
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
    { key: 'insert', label: '新增', text: Number(r.insert_rows ?? 0).toLocaleString('zh-CN') },
    { key: 'update', label: '更新', text: Number(r.update_rows ?? 0).toLocaleString('zh-CN') },
    { key: 'skip', label: '跳过', text: Number(r.skip_rows ?? 0).toLocaleString('zh-CN') },
  ]
})

// 进度环：有百分比时按比例画弧；不确定时画一段弧并旋转；终态画满
const RING_C = 2 * Math.PI * 19
const ringStyle = computed(() => {
  const p = isTerminal.value ? 100 : (pct.value ?? 28)
  return { strokeDasharray: `${RING_C}`, strokeDashoffset: `${RING_C * (1 - p / 100)}` }
})

const errorText = computed(() => importState.value.errorMessage || '未知错误')

function onDismiss(): void {
  store.dismissImportDock()
}
</script>

<template>
  <Teleport to="body">
    <div class="legacy-page legacy-page-crawler progress-dock-portal">
      <Transition name="dock">
        <div
          v-if="showDock"
          id="importDock"
          class="progress-dock show"
          :class="{ 'is-done': isDone, 'is-error': isError }"
          role="status"
          aria-live="polite"
          data-test="import-dock"
        >
          <div class="dock-ring" :class="{ 'is-spin': indeterminate && !isTerminal }" aria-hidden="true">
            <svg viewBox="0 0 44 44">
              <circle class="dock-ring-track" cx="22" cy="22" r="19" />
              <circle class="dock-ring-bar" cx="22" cy="22" r="19" :style="ringStyle" />
            </svg>
            <span class="dock-ring-label">
              <Icon v-if="isDone" name="check" :size="16" />
              <template v-else-if="isError">!</template>
              <template v-else-if="!indeterminate">{{ pct }}<small>%</small></template>
            </span>
          </div>

          <div class="dock-main">
            <div class="dock-title">{{ titleText }}</div>
            <div v-if="isDone" class="dock-stats">
              <span v-for="s in resultStats" :key="s.key" class="dock-stat" :class="`is-${s.key}`"><b>{{ s.text }}</b>{{ s.label }}</span>
            </div>
            <div v-else-if="isError" class="dock-error-text">{{ errorText }}</div>
            <div v-else class="dock-phase">{{ phaseLabel }}</div>
            <div v-if="rowsLabel || elapsedLabel" class="dock-meta">
              <span v-if="rowsLabel && !isTerminal">{{ rowsLabel }}</span>
              <span v-if="elapsedLabel" data-test="import-dock-elapsed">{{ isTerminal ? '耗时' : '已用时' }} {{ elapsedLabel }}</span>
            </div>
          </div>

          <button v-if="isTerminal" type="button" class="dock-dismiss" aria-label="关闭" data-test="import-dock-dismiss" @click="onDismiss">
            <Icon name="x" :size="14" />
          </button>
        </div>
      </Transition>
    </div>
  </Teleport>
</template>

<style scoped>
/* 导入进度浮岛（右下，全局）：进度环 + 阶段 + 行数 / 用时；终态换成结果统计并可收起。
   玻璃底 + 发丝边，色晕随状态变：进行中强调色、完成绿、失败红。 */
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
  --dock-c: var(--accent);
  display: flex;
  align-items: center;
  gap: 14px;
  width: 340px;
  max-width: calc(100vw - 32px);
  padding: 14px 16px 14px 14px;
  border-radius: 18px;
  border: 1px solid transparent;
  background:
    radial-gradient(220px 100px at 0% 50%, color-mix(in srgb, var(--dock-c) 16%, transparent), transparent 75%) padding-box,
    linear-gradient(180deg, rgba(30, 31, 38, 0.92), rgba(18, 19, 24, 0.94)) padding-box,
    linear-gradient(135deg, color-mix(in srgb, var(--dock-c) 50%, transparent), rgba(255, 255, 255, 0.08) 45%, rgba(255, 255, 255, 0.05)) border-box;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.06),
    0 24px 60px -24px rgba(0, 0, 0, 0.8);
  backdrop-filter: blur(16px) saturate(1.2);
  -webkit-backdrop-filter: blur(16px) saturate(1.2);
  z-index: var(--z-dock);
  pointer-events: auto;
}
.progress-dock.is-done {
  --dock-c: #34d399;
}
.progress-dock.is-error {
  --dock-c: #fb7185;
}
:root[data-theme='light'] .progress-dock {
  background:
    radial-gradient(220px 100px at 0% 50%, color-mix(in srgb, var(--dock-c) 12%, transparent), transparent 75%) padding-box,
    linear-gradient(180deg, rgba(255, 255, 255, 0.96), rgba(250, 251, 253, 0.96)) padding-box,
    linear-gradient(135deg, color-mix(in srgb, var(--dock-c) 45%, transparent), rgba(15, 23, 42, 0.1) 45%, rgba(15, 23, 42, 0.06)) border-box;
  box-shadow: 0 20px 50px -24px rgba(15, 23, 42, 0.4);
}
.dock-enter-active,
.dock-leave-active {
  transition:
    transform 260ms var(--easing),
    opacity 220ms var(--easing);
}
.dock-enter-from,
.dock-leave-to {
  transform: translateY(16px);
  opacity: 0;
}
/* 进度环 */
.dock-ring {
  position: relative;
  width: 46px;
  height: 46px;
  flex: none;
}
.dock-ring > svg {
  width: 100%;
  height: 100%;
  transform: rotate(-90deg);
}
.dock-ring-track {
  fill: none;
  stroke: color-mix(in srgb, var(--text) 10%, transparent);
  stroke-width: 3.5;
}
.dock-ring-bar {
  fill: none;
  stroke: var(--dock-c);
  stroke-width: 3.5;
  stroke-linecap: round;
  filter: drop-shadow(0 0 4px color-mix(in srgb, var(--dock-c) 70%, transparent));
  transition: stroke-dashoffset 0.5s var(--easing);
}
.dock-ring.is-spin > svg {
  animation: dock-spin 1.1s linear infinite;
}
@keyframes dock-spin {
  to {
    transform: rotate(270deg);
  }
}
.dock-ring-label {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.dock-ring-label small {
  font-size: 9px;
  margin-left: 1px;
}
.progress-dock.is-done .dock-ring-label {
  color: var(--dock-c);
}
.progress-dock.is-error .dock-ring-label {
  font-size: 16px;
  color: var(--dock-c);
}
.dock-main {
  flex: 1;
  min-width: 0;
}
.dock-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.dock-phase,
.dock-error-text {
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--muted);
}
.dock-error-text {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.dock-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 12px;
  margin-top: 3px;
  font-size: 12px;
  color: var(--text-faint);
}
.dock-stat b {
  margin-right: 3px;
  font-size: 13px;
  font-weight: 700;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.dock-stat.is-insert b {
  color: #34d399;
}
.dock-stat.is-update b {
  color: #60a5fa;
}
:root[data-theme='light'] .dock-stat.is-insert b {
  color: #059669;
}
:root[data-theme='light'] .dock-stat.is-update b {
  color: #2563eb;
}
.dock-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 12px;
  margin-top: 4px;
  font-size: 11px;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.dock-dismiss {
  align-self: flex-start;
  width: 26px;
  height: 26px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: -4px -6px 0 0;
  border-radius: 50%;
  color: var(--muted);
  background: transparent;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.dock-dismiss:hover {
  color: var(--text);
  background: color-mix(in srgb, var(--text) 10%, transparent);
}
@media (max-width: 767px) {
  .progress-dock {
    right: 12px;
    left: 12px;
    bottom: 12px;
    width: auto;
    max-width: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .dock-ring.is-spin > svg {
    animation: none;
  }
  .dock-enter-active,
  .dock-leave-active {
    transition: none;
  }
}
@media (prefers-reduced-transparency: reduce) {
  .progress-dock {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
  }
}
</style>
