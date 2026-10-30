<script setup lang="ts">
// components/CrawlerImportModal.vue —— NSFW 数据导入向导
// 状态机：idle -> previewing -> previewReady/previewBlocked/previewError
//          -> submitting -> polling -> done/applyError
// preview 与 apply 都走后台 job + 前端轮询：preview 上传（受控 XHR 带进度/可取消）后拿到 queued
// preview job，轮询 jobStatus 到终态取 job.preview；apply 提交 import_id 建后台 job 同样轮询。
// 两者复用同一轮询器（startPolling/pollOnce mode 分派），仅终态处理不同。
// previewing/submitting/polling 期间视 busy，锁关闭并 emit busy-change。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import Modal from '@/components/Modal.vue'
import type { ImportIssue } from '@/features/crawler/api'
import { useCrawlerStore } from '@/features/crawler/store'

// 状态机、轮询、preview/apply 双模式、传输抖动重试全部上移到 crawler store（单一真源），
// 切页/关 modal 不丢；本组件只做发起（选文件/确认/重试）+ 展示，与全局 ImportDock 共读同一状态。
const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; imported: []; 'busy-change': [boolean] }>()

const store = useCrawlerStore()
const { importState } = storeToRefs(store)

// 每秒走动的时钟：apply 期间（尤其 committing 无逐行进度）让「已用时」持续跳动。
const now = ref(Date.now())
let _tick: ReturnType<typeof setInterval> | null = null

// 模板沿用的名字全部代理到 store，template/data-test/emit 合同不变。
const state = computed(() => importState.value.status)
const preview = computed(() => importState.value.preview)
const job = computed(() => importState.value.job)
const errorMessage = computed(() => importState.value.errorMessage)
const applyRetryable = computed(() => importState.value.applyRetryable)
const pollRetrying = computed(() => importState.value.pollRetrying)

const busy = computed(() => store.importBusy)
// 关闭 modal 不再随 busy 焊死：ImportDock 全局悬浮窗的设计初衷就是「关掉 modal，进度交给
// 右下角 dock 继续」（store.onImportModalClosed 在 busy 时保留状态、不停轮询；上传中 job 未建
// 则 abort）。故关闭路径（遮罩/ESC/X/footer 关闭）恒可用，导入进行中也能关，不再表现为卡死。
const dismissible = computed(() => true)
const canConfirm = computed(() => state.value === 'previewReady')
const uploadPct = computed(() => store.importUploadPct)
const jobPct = computed(() => store.importJobPct)

const previewErrors = computed<ImportIssue[]>(() => preview.value?.errors ?? [])
const previewWarnings = computed<ImportIssue[]>(() => preview.value?.warnings ?? [])

// 阶段文案：queued / 无 phase 时统一显示等待 worker。committing/backup 无逐行进度，
// 补一句「大库需数十秒」降低「是不是卡死了」的焦虑，与全局 ImportDock 文案一致。
const phaseLabel = computed(() => {
  const j = job.value
  if (!j || j.status === 'queued' || !j.phase) return '已提交，等待导入 worker…'
  if (j.phase === 'reading') return '正在读取源文件'
  if (j.phase === 'analyzing') return '正在分析'
  if (j.phase === 'backup') return '正在备份现有库，大库需数十秒'
  if (j.phase === 'committing') return '正在写入，大库需数十秒，请勿关闭页面'
  return '处理中…'
})

// 已用时：submitting/polling 期间持续走动（now 每秒 tick），committing 无逐行进度时给
// 用户「还在跑」的确定感；终态冻结在 endedAt。startedAt 缺省不显示。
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

// done 终态结果统计：新增/更新/跳过，快照自 applyResult（不随 job 载荷清空）。
const resultStats = computed(() => {
  const r = importState.value.applyResult
  if (!r) return []
  return [
    { key: 'insert', label: '新增', value: r.insert_rows, tone: 'success' },
    { key: 'update', label: '更新', value: r.update_rows, tone: 'info' },
    { key: 'skip', label: '跳过', value: r.skip_rows, tone: 'muted' },
  ]
})

// 预检统计卡片配置（顺序与语义色集中一处，避免模板里散落）。
const previewStats = computed(() => {
  const p = preview.value
  if (!p) return []
  return [
    { key: 'insert', label: '新增', value: p.insert_rows, tone: 'success' },
    { key: 'update', label: '更新', value: p.update_rows, tone: 'info' },
    { key: 'skip', label: '跳过', value: p.skip_rows, tone: 'muted' },
    { key: 'stale', label: '陈旧', value: p.stale_rows, tone: 'muted' },
    { key: 'conflict', label: '冲突', value: p.conflict_rows, tone: 'error' },
  ]
})

// 浏览器刷新/关闭最佳努力提示：busy 期间注册 beforeunload，离开时移除。
function onBeforeUnload(e: BeforeUnloadEvent): void {
  e.preventDefault()
  // 现代浏览器忽略自定义文案，但需设置 returnValue 才弹确认。
  e.returnValue = '导入进行中，离开将中断导入。'
}

watch(busy, (v) => {
  emit('busy-change', v)
  if (typeof window === 'undefined') return
  if (v) window.addEventListener('beforeunload', onBeforeUnload)
  else window.removeEventListener('beforeunload', onBeforeUnload)
})

// done 终态：通知父页面刷新（缓存清理/刷墙由父页面处理，保持旧合同）。
watch(state, (s) => {
  if (s === 'done') emit('imported')
})

// 关闭 modal：上传中（job 未建）abort，其余交给 store/dock 继续。只在「开 → 关」时触发，
// 挂载时不调，否则回到海报墙会把浮岛上还在展示的完成结果重置掉。
watch(
  () => props.open,
  (open) => {
    if (!open) store.onImportModalClosed()
  },
)
// 开关同步给全局浮岛：弹窗开着时浮岛让开，关掉后浮岛接着显示进度
watch(
  () => props.open,
  (open) => {
    store.importModalOpen = open
  },
  { immediate: true },
)

async function onFileChange(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  await store.startImportPreview(file)
}

async function onConfirm(): Promise<void> {
  if (!canConfirm.value) return
  await store.submitImportApply()
}

function retryImport(): void {
  store.retryImport()
}

function chooseAnother(): void {
  store.resetImportToIdle()
}

// 关闭恒放行：busy（上传/提交/轮询）时交给 store.onImportModalClosed 决定——上传中 job 未建则
// abort，job 已建则保留状态由全局 ImportDock 继续跑。不再吞掉关闭点击导致「点什么都没反应」。
function handleClose(): void {
  emit('close')
}

// 每秒 tick 让「已用时」持续走动（committing 无逐行进度时的确定感来源）。
onMounted(() => {
  _tick = setInterval(() => {
    now.value = Date.now()
  }, 1000)
})
onBeforeUnmount(() => {
  if (_tick) clearInterval(_tick)
  _tick = null
  store.importModalOpen = false
  if (typeof window !== 'undefined') window.removeEventListener('beforeunload', onBeforeUnload)
})
</script>

<template>
  <Modal
    :open="open"
    id="crawlerImportModal"
    feature="crawler"
    title="导入数据"
    :dismissible="dismissible"
    @close="handleClose"
  >
    <div class="import-body">
      <div data-test="import-state" class="import-state" aria-hidden="true">{{ state }}</div>

      <!-- 文件选择：idle 与预检有结果（可重选）时可见 -->
      <div
        v-if="state === 'idle' || state === 'previewReady' || state === 'previewBlocked' || state === 'previewError'"
        class="import-file-group"
      >
        <label class="form-label" for="importFileInput">选择要导入的文件</label>
        <label class="import-dropzone" for="importFileInput">
          <span class="import-dropzone-icon" aria-hidden="true">↥</span>
          <span class="import-dropzone-text">点击选择文件</span>
          <span class="import-dropzone-hint">支持 public.db / nsfw.db / CSV</span>
        </label>
        <input
          id="importFileInput"
          data-test="import-file"
          class="import-file-input"
          type="file"
          accept=".db,.sqlite,.sqlite3,.csv"
          @change="onFileChange"
        />
      </div>

      <!-- 上传阶段：job 尚未建立，展示上传进度 -->
      <div v-if="state === 'previewing' && !job" class="import-progress-card" aria-live="polite">
        <div class="import-progress-head">
          <span class="import-progress-title">
            <span class="import-dot" />
            上传中
          </span>
          <span class="import-progress-pct">{{ uploadPct !== null ? uploadPct + '%' : '上传中…' }}</span>
        </div>
        <div class="import-bar" :class="{ indeterminate: uploadPct === null }">
          <i :style="uploadPct !== null ? { transform: `scaleX(${uploadPct / 100})` } : undefined" />
        </div>
        <div v-if="elapsedLabel" class="import-progress-meta-row">
          <span class="import-progress-meta" data-test="import-elapsed">已用时 {{ elapsedLabel }}</span>
        </div>
      </div>

      <!-- 预检 job 轮询阶段：上传完成、后台跑分类，展示 reading/analyzing 进度 -->
      <div v-if="state === 'previewing' && job" class="import-progress-card" aria-live="polite">
        <div class="import-progress-head">
          <span class="import-progress-title"><span class="import-dot" />{{ phaseLabel }}</span>
          <span v-if="jobPct !== null" class="import-progress-pct">{{ jobPct }}%</span>
        </div>
        <div class="import-bar" :class="{ indeterminate: jobPct === null }">
          <i :style="jobPct !== null ? { transform: `scaleX(${jobPct / 100})` } : undefined" />
        </div>
        <div class="import-progress-meta-row">
          <span v-if="job && job.total_rows" class="import-progress-meta">
            {{ job.progress_rows }} / {{ job.total_rows }} 行
          </span>
          <span v-if="elapsedLabel" class="import-progress-meta" data-test="import-preview-elapsed">
            已用时 {{ elapsedLabel }}
          </span>
        </div>
        <div v-if="pollRetrying" data-test="import-poll-retry" class="import-alert import-alert-warn">
          轮询暂时失败，正在重试…
        </div>
      </div>

      <!-- 预检统计 -->
      <div
        v-if="preview && (state === 'previewReady' || state === 'previewBlocked')"
        class="import-stats"
        aria-live="polite"
      >
        <div
          v-for="s in previewStats"
          :key="s.key"
          class="import-stat"
          :class="`tone-${s.tone}`"
        >
          <span class="import-stat-value">{{ s.value }}</span>
          <span class="import-stat-label">{{ s.label }}</span>
        </div>
      </div>

      <ul v-if="previewWarnings.length" class="import-notes import-notes-warn" aria-live="polite">
        <li v-for="(w, i) in previewWarnings" :key="'w' + i">{{ w.message }}</li>
      </ul>

      <ul v-if="state === 'previewBlocked'" class="import-notes import-notes-error" role="alert">
        <li v-for="(er, i) in previewErrors" :key="'e' + i">{{ er.message }}</li>
      </ul>

      <div v-if="state === 'previewError'" class="import-alert import-alert-error" role="alert">
        预检失败：{{ errorMessage }}
      </div>

      <!-- 提交建 job -->
      <div v-if="state === 'submitting'" class="import-progress-card" aria-live="polite">
        <div class="import-progress-head">
          <span class="import-progress-title"><span class="import-dot" />提交中</span>
        </div>
        <div class="import-bar indeterminate"><i /></div>
      </div>

      <!-- 后台 job 轮询进度 -->
      <div v-if="state === 'polling'" class="import-progress-card" aria-live="polite">
        <div class="import-progress-head">
          <span class="import-progress-title"><span class="import-dot" />{{ phaseLabel }}</span>
          <span v-if="jobPct !== null" class="import-progress-pct">{{ jobPct }}%</span>
        </div>
        <div class="import-bar" :class="{ indeterminate: jobPct === null }">
          <i :style="jobPct !== null ? { transform: `scaleX(${jobPct / 100})` } : undefined" />
        </div>
        <div class="import-progress-meta-row">
          <span v-if="job && job.total_rows" class="import-progress-meta">
            {{ job.progress_rows }} / {{ job.total_rows }} 行
          </span>
          <span v-if="elapsedLabel" class="import-progress-meta" data-test="import-elapsed">
            已用时 {{ elapsedLabel }}
          </span>
        </div>
        <div v-if="pollRetrying" data-test="import-poll-retry" class="import-alert import-alert-warn">
          轮询暂时失败，正在重试…
        </div>
      </div>

      <!-- 完成 -->
      <div v-if="state === 'done'" class="import-result import-result-ok" aria-live="polite">
        <span class="import-result-icon" aria-hidden="true">✓</span>
        <p class="import-result-title">导入完成</p>
        <div v-if="resultStats.length" class="import-stats" data-test="import-result-stats">
          <div
            v-for="s in resultStats"
            :key="s.key"
            class="import-stat"
            :class="`tone-${s.tone}`"
          >
            <span class="import-stat-value">{{ s.value }}</span>
            <span class="import-stat-label">{{ s.label }}</span>
          </div>
        </div>
        <p v-if="elapsedLabel" class="import-result-detail" data-test="import-done-elapsed">耗时 {{ elapsedLabel }}</p>
        <button type="button" class="btn btn-secondary" data-test="import-next" @click="chooseAnother">
          继续导入下一份
        </button>
      </div>

      <!-- 失败 -->
      <div v-if="state === 'applyError'" class="import-result import-result-error" role="alert">
        <span class="import-result-icon" aria-hidden="true">!</span>
        <p class="import-result-title">导入失败</p>
        <p v-if="errorMessage" class="import-result-detail">{{ errorMessage }}</p>
        <button
          v-if="applyRetryable"
          type="button"
          class="btn btn-secondary"
          data-test="import-retry"
          @click="retryImport"
        >
          重试导入
        </button>
        <button
          v-else
          type="button"
          class="btn btn-secondary"
          data-test="import-reselect"
          @click="chooseAnother"
        >
          重新选择文件
        </button>
      </div>
    </div>

    <template #footer>
      <button type="button" class="btn" @click="handleClose">关闭</button>
      <button
        type="button"
        class="btn btn-primary"
        data-test="import-confirm"
        :disabled="!canConfirm"
        @click="onConfirm"
      >
        确认导入
      </button>
    </template>
  </Modal>
</template>

<style scoped>
/* 视觉对齐 dedup 的 ProgressDock：渐变进度条 + 语义色统计卡；行为/文案/data-test 不变。 */
.import-state {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
.import-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* —— 文件选择 dropzone —— */
.import-file-group {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.import-file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
.import-dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 26px 16px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--glass-bg);
  cursor: pointer;
  text-align: center;
  transition:
    border-color var(--motion) var(--easing),
    background var(--motion) var(--easing);
}
.import-dropzone:hover {
  border-color: var(--accent);
  background: var(--accent-glow);
}
.import-dropzone-icon {
  font-size: 22px;
  line-height: 1;
  color: var(--accent-text);
}
.import-dropzone-text {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
}
.import-dropzone-hint {
  font-size: var(--fs-sm);
  color: var(--muted);
}

/* —— 进度卡（上传 / 提交 / 轮询共用）—— */
.import-progress-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--glass-bg);
}
.import-progress-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--fs-sm);
}
.import-progress-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
  color: var(--text);
}
.import-progress-pct {
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.import-progress-meta {
  font-size: var(--fs-sm);
  color: var(--faint);
  font-variant-numeric: tabular-nums;
}
/* 行进度 + 已用时并排（committing 无行进度时只剩已用时）。 */
.import-progress-meta-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}
/* done 终态结果统计与顶部图标/标题间留白。 */
.import-stats-result {
  width: 100%;
  margin-top: 4px;
}
.import-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 8px var(--accent-glow);
  animation: importDotPulse 1.4s ease-in-out infinite;
}

/* 渐变进度条（复用 ProgressDock 语言）*/
.import-bar {
  height: 6px;
  border-radius: 3px;
  background: rgba(255, 255, 255, 0.08);
  overflow: hidden;
}
.import-bar > i {
  display: block;
  height: 100%;
  width: 100%;
  transform-origin: left center;
  transform: scaleX(0);
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  transition: transform 320ms var(--easing);
}
.import-bar.indeterminate > i {
  width: 42%;
  transform: translateX(-110%);
  animation: dockIndeterminate 1.35s ease-in-out infinite;
}

/* —— 预检统计卡 —— */
.import-stats {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: var(--space-2);
}
.import-stat {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 12px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--glass-bg);
}
.import-stat-value {
  font-size: var(--fs-md);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text);
}
.import-stat-label {
  font-size: var(--fs-xs);
  color: var(--muted);
}
.import-stat.tone-success .import-stat-value {
  color: var(--state-success);
}
.import-stat.tone-info .import-stat-value {
  color: var(--state-info);
}
.import-stat.tone-error .import-stat-value {
  color: var(--state-error);
}

/* —— 提示列表 / 警告 / 错误 —— */
.import-notes {
  margin: 0;
  padding: 12px 14px 12px 30px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  line-height: 1.5;
}
.import-notes-warn {
  background: color-mix(in srgb, var(--state-warning) 12%, transparent);
  color: var(--state-warning);
}
.import-notes-error {
  background: color-mix(in srgb, var(--state-error) 12%, transparent);
  color: var(--state-error);
}
.import-alert {
  padding: 10px 14px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
}
.import-alert-warn {
  background: color-mix(in srgb, var(--state-warning) 12%, transparent);
  color: var(--state-warning);
}
.import-alert-error {
  background: color-mix(in srgb, var(--state-error) 12%, transparent);
  color: var(--state-error);
}

/* —— 终态结果卡 —— */
.import-result {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 24px 16px;
  border-radius: var(--radius-md);
  text-align: center;
}
.import-result-ok {
  background: color-mix(in srgb, var(--state-success) 10%, transparent);
}
.import-result-error {
  background: color-mix(in srgb, var(--state-error) 10%, transparent);
}
.import-result-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  font-size: 20px;
  font-weight: 700;
  color: #fff;
}
.import-result-ok .import-result-icon {
  background: var(--state-success);
}
.import-result-error .import-result-icon {
  background: var(--state-error);
}
.import-result-title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
}
.import-result-detail {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--muted);
  word-break: break-word;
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
/* 状态点脉冲：dedup 的 syncPulse 只在 dedup.css 全局层，crawler 页未引入，故本地定义。 */
@keyframes importDotPulse {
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
@media (max-width: 560px) {
  .import-stats {
    grid-template-columns: repeat(3, 1fr);
  }
}
@media (prefers-reduced-motion: reduce) {
  .import-bar.indeterminate > i {
    transform: translateX(0);
    animation: none;
  }
  .import-dot {
    animation: none;
  }
}
</style>
