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
import Icon from '@/components/Icon.vue'
import Modal from '@/components/Modal.vue'
import type { ImportIssue } from '@/features/crawler/api'
import { useCrawlerStore } from '@/features/crawler/store'
import { sourceLabel } from '@/features/crawler/sourceMap'
import { sourceColor } from '@/features/crawler/tasksPalette'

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
const canConfirm = computed(() => state.value === 'previewReady' && !upToDate.value)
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

const fmtNum = (n: number | null | undefined): string => Number(n ?? 0).toLocaleString('zh-CN')
function fmtBytes(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return ''
  const units = ['B', 'KB', 'MB', 'GB']
  let v = n
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i += 1
  }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`
}

// 顶部四步：选文件 → 预检 → 确认 → 写入。预检发现问题时「预检」标红，写入失败时「写入」标红。
type StepState = 'done' | 'current' | 'busy' | 'error' | 'todo'
const steps = computed<Array<{ key: string; label: string; state: StepState }>>(() => {
  const s = state.value
  const plan: Record<string, StepState[]> = {
    idle: ['current', 'todo', 'todo', 'todo'],
    previewing: ['done', 'busy', 'todo', 'todo'],
    previewError: ['done', 'error', 'todo', 'todo'],
    previewBlocked: ['done', 'error', 'todo', 'todo'],
    previewReady: ['done', 'done', 'current', 'todo'],
    submitting: ['done', 'done', 'done', 'busy'],
    polling: ['done', 'done', 'done', 'busy'],
    done: ['done', 'done', 'done', 'done'],
    applyError: ['done', 'done', 'done', 'error'],
  }
  const states = plan[s] ?? plan.idle
  return ['选择文件', '预检', '确认', '写入'].map((label, i) => ({ key: label, label, state: states[i] }))
})

// 预检结果里的文件信息与来源分布
const fileInfo = computed(() => {
  const p = preview.value
  if (!p) return null
  return {
    name: p.file_name || '未命名文件',
    type: p.file_type === 'csv' ? 'CSV' : 'SQLite',
    size: fmtBytes(Number(p.file_size)),
    rows: fmtNum(p.source_rows),
    sources: Object.entries(p.sources ?? {}).map(([id, n]) => ({ id, label: sourceLabel(id), color: sourceColor(id), rows: fmtNum(n) })),
  }
})

// 行数构成：新增 / 更新会写入，其余只统计。小于 1.5% 的段也给出最小宽度，保证看得见。
const composition = computed(() => {
  const p = preview.value
  if (!p) return []
  const parts = [
    { key: 'insert', label: '新增', value: p.insert_rows, color: '#34d399', write: true },
    { key: 'update', label: '更新', value: p.update_rows, color: '#60a5fa', write: true },
    { key: 'skip', label: '跳过', value: p.skip_rows, color: '#64748b', write: false },
    { key: 'stale', label: '陈旧', value: p.stale_rows, color: '#a78bfa', write: false },
    { key: 'conflict', label: '冲突', value: p.conflict_rows, color: '#f59e0b', write: false },
    { key: 'invalid', label: '无效', value: p.invalid_rows, color: '#fb7185', write: false },
  ]
  const total = parts.reduce((sum, x) => sum + Math.max(0, Number(x.value) || 0), 0) || 1
  return parts.map((x) => {
    const v = Math.max(0, Number(x.value) || 0)
    return { ...x, text: fmtNum(v), grow: v ? Math.max(v / total, 0.015) : 0 }
  })
})
const writeRows = computed(() => (preview.value ? preview.value.insert_rows + preview.value.update_rows : 0))
// 新增 / 更新都是 0 时：后端报了缺标记数就按数说（0 = 库已是最新，后端不备份也不写）；没报的旧后端照样备份再补标记
const noRowWrites = computed(() => state.value === 'previewReady' && writeRows.value === 0)
const flagsMissing = computed(() => preview.value?.flags_missing_rows)
const upToDate = computed(() => noRowWrites.value && flagsMissing.value === 0)

// 预检问题清单：错误在前、警告在后，带行号 / 来源，默认只露前几条
const showAllIssues = ref(false)
watch(preview, () => {
  showAllIssues.value = false
})
const issues = computed(() =>
  [
    ...previewErrors.value.map((x) => ({ ...x, level: 'error' as const })),
    ...previewWarnings.value.map((x) => ({ ...x, level: 'warn' as const })),
  ].map((x) => ({
    ...x,
    where: [x.row ? `第 ${x.row} 行` : '', x.source ? sourceLabel(x.source) : '', x.tid ? `TID ${x.tid}` : ''].filter(Boolean).join(' · '),
  })),
)
const ISSUE_PREVIEW = 4
const shownIssues = computed(() => (showAllIssues.value ? issues.value : issues.value.slice(0, ISSUE_PREVIEW)))
// 进度面板的阶段线，与后端 import_service 的 phase 顺序一致：
// 预检 job：上传 → reading → analyzing；写入 job：提交 → reading → analyzing → backup → committing
// （写入时没有要写的，analyzing 之后直接结束，不经过备份 / 写入）
const PREVIEW_PHASES = [
  { key: 'upload', label: '上传' },
  { key: 'reading', label: '读取' },
  { key: 'analyzing', label: '分析' },
]
const APPLY_PHASES = [
  { key: 'submit', label: '提交' },
  { key: 'reading', label: '读取' },
  { key: 'analyzing', label: '分析' },
  { key: 'backup', label: '备份' },
  { key: 'committing', label: '写入' },
]
const isWriting = computed(() => state.value === 'submitting' || state.value === 'polling')
const isUploading = computed(() => state.value === 'previewing' && !job.value)
const phaseSteps = computed(() => {
  const list = isWriting.value ? APPLY_PHASES : PREVIEW_PHASES
  let active = 0
  const j = job.value
  if (state.value === 'previewing' && j) active = j.phase === 'analyzing' ? 2 : 1
  if (state.value === 'polling' && j) {
    const idx = list.findIndex((x) => x.key === j.phase)
    active = idx >= 0 ? idx : 1
  }
  return list.map((x, i) => ({ ...x, state: i < active ? 'done' : i === active ? 'current' : 'todo' }))
})
// 文件选择 input 在能（重新）选文件的状态下都在，预检有结果时由「换一个文件」触发
const canPickFile = computed(() => ['idle', 'previewReady', 'previewBlocked', 'previewError'].includes(state.value))
const progressPct = computed<number | null>(() => (isUploading.value ? uploadPct.value : jobPct.value))
const progressTitle = computed(() => {
  if (isUploading.value) return '正在上传源文件'
  if (state.value === 'submitting') return '正在提交'
  return phaseLabel.value
})
const progressRows = computed(() => {
  const j = job.value
  if (isUploading.value || !j || !j.total_rows) return ''
  return `${fmtNum(j.progress_rows)} / ${fmtNum(j.total_rows)} 行`
})

// 页脚：确认只在写入前出现；进行中提示可以关掉弹窗，进度交给右下角浮岛
const showConfirm = computed(() => ['idle', 'previewing', 'previewReady', 'previewBlocked', 'previewError'].includes(state.value))
const confirmText = computed(() => {
  if (upToDate.value) return '无需导入'
  if (noRowWrites.value) return flagsMissing.value ? `补齐 ${fmtNum(flagsMissing.value)} 篇的标记` : '仍要导入'
  return state.value === 'previewReady' && writeRows.value ? `确认导入 ${fmtNum(writeRows.value)} 行` : '确认导入'
})
const footHint = computed(() => {
  if (busy.value) return '可以关掉弹窗，导入在后台继续，进度在右下角'
  if (upToDate.value) return '库里已经是最新：没有要新增、更新或补标记的行'
  if (noRowWrites.value && flagsMissing.value) return `没有要新增或更新的行，${fmtNum(flagsMissing.value)} 篇缺标记，写入会补上；写入前会先备份现有库`
  if (noRowWrites.value) return '没有要新增或更新的行，导入只会补齐缺失的标记，但仍会先备份整个库'
  if (state.value === 'previewReady') return '写入前会先备份现有库'
  return ''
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
    max-width="640px"
    fit-content
    :dismissible="dismissible"
    @close="handleClose"
  >
    <div class="import-body">
      <div data-test="import-state" class="import-state" aria-hidden="true">{{ state }}</div>

      <ol class="im-steps" aria-label="导入步骤">
        <li v-for="(st, i) in steps" :key="st.key" class="im-step" :class="`is-${st.state}`">
          <span class="im-step-dot" aria-hidden="true">
            <Icon v-if="st.state === 'done'" name="check" :size="11" />
            <template v-else-if="st.state === 'error'">!</template>
            <template v-else>{{ i + 1 }}</template>
          </span>
          <span class="im-step-label">{{ st.label }}</span>
        </li>
      </ol>

      <input
        v-if="canPickFile"
        id="importFileInput"
        data-test="import-file"
        class="import-file-input"
        type="file"
        accept=".db,.sqlite,.sqlite3,.csv"
        @change="onFileChange"
      />

      <label v-if="state === 'idle' || state === 'previewError'" class="im-drop" for="importFileInput">
        <span class="im-drop-ico" aria-hidden="true"><Icon name="import" :size="22" /></span>
        <span class="im-drop-title">{{ state === 'previewError' ? '换一个文件再试' : '选择要导入的文件' }}</span>
        <span class="im-drop-hint">支持 public.db / nsfw.db / CSV，写入前会先预检</span>
      </label>
      <div v-if="state === 'previewError'" class="im-alert" role="alert">
        <Icon name="alert" :size="14" /><span>预检失败：{{ errorMessage }}</span>
      </div>

      <section v-if="state === 'previewing' || isWriting" class="im-progress import-progress-card" aria-live="polite">
        <div class="im-progress-head">
          <span class="im-progress-title"><i class="im-pulse" aria-hidden="true"></i>{{ progressTitle }}</span>
          <span v-if="progressPct !== null" class="im-progress-pct">{{ progressPct }}<small>%</small></span>
        </div>
        <div class="im-bar" :class="{ 'is-indeterminate': progressPct === null }">
          <i :style="progressPct !== null ? { transform: `scaleX(${progressPct / 100})` } : undefined"></i>
        </div>
        <ol class="im-phases">
          <li v-for="ph in phaseSteps" :key="ph.key" :class="`is-${ph.state}`">{{ ph.label }}</li>
        </ol>
        <div class="im-progress-meta">
          <span v-if="progressRows">{{ progressRows }}</span>
          <span v-if="elapsedLabel" :data-test="state === 'previewing' && job ? 'import-preview-elapsed' : 'import-elapsed'">已用时 {{ elapsedLabel }}</span>
        </div>
        <div v-if="pollRetrying" data-test="import-poll-retry" class="im-retry">
          <i aria-hidden="true"></i>轮询暂时失败，正在重试…
        </div>
      </section>
      <template v-if="preview && fileInfo && (state === 'previewReady' || state === 'previewBlocked')">
        <section class="im-file">
          <span class="im-file-ico" aria-hidden="true">{{ fileInfo.type === 'CSV' ? 'CSV' : 'DB' }}</span>
          <div class="im-file-main">
            <div class="im-file-name" :title="fileInfo.name">{{ fileInfo.name }}</div>
            <div class="im-file-meta">
              <span>{{ fileInfo.type }}</span>
              <span v-if="fileInfo.size">{{ fileInfo.size }}</span>
              <span>{{ fileInfo.rows }} 行</span>
              <span v-for="src in fileInfo.sources" :key="src.id" class="im-file-src"><i :style="{ background: src.color }"></i>{{ src.label }} {{ src.rows }}</span>
            </div>
          </div>
          <label class="im-file-change" for="importFileInput">换一个文件</label>
        </section>

        <section class="im-plan">
          <div class="im-plan-head">
            <span class="im-plan-label">{{ state === 'previewBlocked' ? '修好下面的问题才能导入' : '将写入' }}</span>
            <span v-if="state === 'previewReady'" class="im-plan-num">{{ fmtNum(writeRows) }}<small>行</small></span>
          </div>
          <div class="im-comp" role="img" :aria-label="composition.map((c) => `${c.label} ${c.text}`).join('，')">
            <i v-for="c in composition.filter((x) => x.grow)" :key="c.key" :style="{ flexGrow: c.grow, '--c': c.color }" :class="{ 'is-write': c.write }"></i>
          </div>
          <div class="import-stats">
            <div v-for="c in composition.filter((x) => x.write || x.grow)" :key="c.key" class="import-stat" :class="{ 'is-write': c.write }">
              <span class="import-stat-value">{{ c.text }}</span><span class="import-stat-label"><i :style="{ background: c.color }"></i>{{ c.label }}</span>
            </div>
          </div>
        </section>

        <section v-if="issues.length" class="im-issues">
          <div class="im-issues-head">
            <span>{{ previewErrors.length ? `${previewErrors.length} 个问题` : '' }}{{ previewErrors.length && previewWarnings.length ? '，' : '' }}{{ previewWarnings.length ? `${previewWarnings.length} 条提醒` : '' }}</span>
            <span v-if="preview.truncated_errors" class="im-issues-trunc">只列出了前面一部分</span>
          </div>
          <ul class="im-issue-list" :class="previewErrors.length ? 'import-notes-error' : 'import-notes-warn'" :role="state === 'previewBlocked' ? 'alert' : undefined">
            <li v-for="(it, i) in shownIssues" :key="i" class="im-issue" :class="`is-${it.level}`">
              <i aria-hidden="true"></i>
              <span class="im-issue-msg">{{ it.message }}</span>
              <span v-if="it.where" class="im-issue-where">{{ it.where }}</span>
            </li>
          </ul>
          <button v-if="issues.length > shownIssues.length || showAllIssues" type="button" class="im-issues-more" @click="showAllIssues = !showAllIssues">
            {{ showAllIssues ? '收起' : `展开其余 ${issues.length - shownIssues.length} 条` }}
          </button>
        </section>
      </template>
      <section v-if="state === 'done'" class="im-result is-ok" aria-live="polite">
        <span class="im-result-ico" aria-hidden="true"><Icon name="check" :size="22" /></span>
        <p class="im-result-title">导入完成</p>
        <div v-if="resultStats.length" class="im-result-stats import-stats" data-test="import-result-stats">
          <div v-for="s in resultStats" :key="s.key" class="import-stat">
            <span class="import-stat-value">{{ fmtNum(s.value) }}</span><span class="import-stat-label">{{ s.label }}</span>
          </div>
        </div>
        <p class="im-result-meta">
          <span v-if="elapsedLabel" data-test="import-done-elapsed">耗时 {{ elapsedLabel }}</span>
          <span v-if="importState.applyResult?.backup_name">原库已备份为 {{ importState.applyResult.backup_name }}</span>
        </p>
        <button type="button" class="btn btn-secondary" data-test="import-next" @click="chooseAnother">继续导入下一份</button>
      </section>

      <section v-if="state === 'applyError'" class="im-result is-error" role="alert">
        <span class="im-result-ico" aria-hidden="true">!</span>
        <p class="im-result-title">导入失败</p>
        <p v-if="errorMessage" class="im-result-detail">{{ errorMessage }}</p>
        <button v-if="applyRetryable" type="button" class="btn btn-secondary" data-test="import-retry" @click="retryImport">重试导入</button>
        <button v-else type="button" class="btn btn-secondary" data-test="import-reselect" @click="chooseAnother">重新选择文件</button>
      </section>
    </div>

    <template #footer>
      <span v-if="footHint" class="im-foot-hint">{{ footHint }}</span>
      <button type="button" class="btn" @click="handleClose">{{ state === 'done' ? '完成' : '关闭' }}</button>
      <button
        v-if="showConfirm"
        type="button"
        class="btn btn-primary"
        data-test="import-confirm"
        :disabled="!canConfirm"
        @click="onConfirm"
      >
        {{ confirmText }}
      </button>
    </template>
  </Modal>
</template>

<style src="../crawler-sheet.css"></style>

<style scoped>
/* 导入向导：顶部四步 + 一块随状态切换的主体（选文件 / 进度 / 预检结果 / 完成 / 失败）。
   状态色只落在圆点、细线和小图标上，不整块染色。 */
.import-state,
.import-file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
.import-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
/* 渐变大数字（任务页 .bt-num 的同款，这里海报墙页面不会加载任务页样式，所以自带一份） */
.im-progress-pct,
.im-plan-num,
.im-result-stats .import-stat-value {
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
  background: linear-gradient(180deg, #fff 20%, rgba(255, 255, 255, 0.62));
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
:root[data-theme='light'] .im-progress-pct,
:root[data-theme='light'] .im-plan-num,
:root[data-theme='light'] .im-result-stats .import-stat-value {
  background: linear-gradient(180deg, #0f172a 20%, #475569);
  -webkit-background-clip: text;
  background-clip: text;
}
/* 四步 */
.im-steps {
  display: flex;
  align-items: center;
  margin: 2px 0 4px;
  padding: 0;
  list-style: none;
}
.im-step {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 12px;
  color: var(--text-faint);
}
.im-step:last-child {
  flex: none;
}
.im-step:not(:last-child)::after {
  content: '';
  flex: 1;
  height: 1px;
  margin: 0 10px;
  background: var(--sheet-line-strong);
}
.im-step.is-done:not(:last-child)::after {
  background: linear-gradient(90deg, var(--accent), color-mix(in srgb, var(--accent) 35%, transparent));
}
.im-step-dot {
  width: 22px;
  height: 22px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  font-size: 11px;
  font-weight: 700;
  color: var(--muted);
  background: var(--sheet-field);
  box-shadow: inset 0 0 0 1px var(--sheet-line-strong);
}
.im-step-label {
  white-space: nowrap;
}
.im-step:is(.is-current, .is-busy, .is-error) .im-step-label {
  color: var(--text);
  font-weight: 600;
}
.im-step:is(.is-current, .is-busy) .im-step-dot {
  color: #0d0e12;
  background: linear-gradient(180deg, var(--accent-2, #ffb347), var(--accent));
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 18%, transparent);
}
.im-step.is-busy .im-step-dot {
  animation: im-ring 1.6s ease-out infinite;
}
.im-step.is-done .im-step-dot {
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 16%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 45%, transparent);
}
.im-step.is-error .im-step-dot {
  color: #fff;
  background: #f43f5e;
  box-shadow: 0 0 0 4px rgba(244, 63, 94, 0.18);
}
@keyframes im-ring {
  0% {
    box-shadow: 0 0 0 0 color-mix(in srgb, var(--accent) 45%, transparent);
  }
  100% {
    box-shadow: 0 0 0 9px transparent;
  }
}
/* 选文件 */
.im-drop {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 34px 16px 30px;
  border-radius: 16px;
  border: 1px dashed var(--sheet-line-strong);
  cursor: pointer;
  text-align: center;
  background:
    radial-gradient(280px 130px at 50% 0%, color-mix(in srgb, var(--accent) 13%, transparent), transparent 80%),
    var(--sheet-surface);
  transition: border-color var(--motion-fast) var(--easing);
}
.im-drop:hover,
.import-file-input:focus-visible + .im-drop {
  border-color: color-mix(in srgb, var(--accent) 60%, transparent);
}
.im-drop-ico {
  width: 50px;
  height: 50px;
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 15px;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  box-shadow: 0 12px 30px -14px var(--accent);
}
.im-drop-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}
.im-drop-hint {
  font-size: 12px;
  color: var(--text-faint);
}
.im-alert {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--text);
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, #fb7185 45%, transparent);
}
.im-alert :deep(svg) {
  flex: none;
  margin-top: 2px;
  color: #fb7185;
}
/* 进度：渐变大数字 + 发光进度条 + 阶段线 */
.im-progress {
  padding: 18px 18px 16px;
  border-radius: 16px;
  background:
    radial-gradient(320px 120px at 0% 0%, color-mix(in srgb, var(--accent) 12%, transparent), transparent 80%),
    var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.im-progress-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.im-progress-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.im-pulse {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 10px var(--accent);
  animation: im-pulse 1.4s ease-in-out infinite;
}
@keyframes im-pulse {
  50% {
    opacity: 0.35;
  }
}
.im-progress-pct {
  font-size: 34px;
}
.im-progress-pct small {
  font-size: 15px;
  margin-left: 2px;
}
.im-bar {
  position: relative;
  height: 6px;
  border-radius: 999px;
  overflow: hidden;
  background: var(--sheet-field);
}
.im-bar i {
  position: absolute;
  inset: 0;
  border-radius: inherit;
  transform-origin: left center;
  background: linear-gradient(90deg, var(--accent), var(--accent-2, #ffb347));
  box-shadow: 0 0 12px color-mix(in srgb, var(--accent) 60%, transparent);
  transition: transform 0.4s var(--easing);
}
.im-bar.is-indeterminate i {
  width: 38%;
  animation: im-slide 1.3s ease-in-out infinite;
}
@keyframes im-slide {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(270%);
  }
}
.im-phases {
  display: flex;
  gap: 6px;
  margin: 14px 0 0;
  padding: 0;
  list-style: none;
}
.im-phases li {
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  color: var(--text-faint);
  background: var(--sheet-field);
}
.im-phases li.is-done {
  color: var(--muted);
}
.im-phases li.is-current {
  color: var(--text);
  font-weight: 600;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 55%, transparent);
}
.im-progress-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin-top: 12px;
  font-size: 12px;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.im-retry {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  font-size: 12px;
  color: var(--muted);
}
.im-retry i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #f59e0b;
}
/* 文件卡 */
.im-file {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.im-file-ico {
  width: 40px;
  height: 46px;
  flex: none;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  padding-bottom: 7px;
  border-radius: 8px 14px 8px 8px;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.04em;
  color: #fff;
  background: linear-gradient(160deg, #8b5cf6, #4f46e5);
  box-shadow: 0 10px 24px -12px #6366f1;
}
.im-file-main {
  flex: 1;
  min-width: 0;
}
.im-file-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.im-file-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 12px;
  margin-top: 3px;
  font-size: 12px;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.im-file-src {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.im-file-src i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.im-file-change {
  flex: none;
  padding: 6px 10px;
  border-radius: 9px;
  font-size: 12px;
  cursor: pointer;
  color: var(--muted);
  background: var(--sheet-field);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.im-file-change:hover {
  color: var(--text);
}
/* 将写入多少 + 行数构成条 */
.im-plan {
  padding: 16px 16px 14px;
  border-radius: 16px;
  background:
    radial-gradient(300px 110px at 0% 0%, rgba(52, 211, 153, 0.12), transparent 80%),
    var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.im-plan-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.im-plan-label {
  font-size: 13px;
  color: var(--muted);
}
.im-plan-num {
  font-size: 32px;
}
.im-plan-num small {
  margin-left: 4px;
  font-size: 13px;
  font-weight: 600;
}
.im-comp {
  display: flex;
  gap: 2px;
  height: 10px;
  border-radius: 999px;
  overflow: hidden;
  background: var(--sheet-field);
}
.im-comp i {
  min-width: 3px;
  opacity: 0.55;
  background: var(--c);
}
.im-comp i.is-write {
  opacity: 1;
  box-shadow: 0 0 10px var(--c);
}
.import-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 22px;
  margin-top: 12px;
}
.import-stat {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.import-stat-value {
  font-size: 15px;
  font-weight: 600;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.import-stat.is-write .import-stat-value {
  font-size: 18px;
  color: var(--text);
}
.import-stat-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-faint);
}
.import-stat-label i {
  width: 7px;
  height: 7px;
  border-radius: 2px;
}
/* 问题清单：一条一行，圆点表示错误 / 提醒 */
.im-issues {
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.im-issues-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 12px;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.im-issues-trunc {
  font-size: 12px;
  font-weight: 400;
  color: var(--text-faint);
}
.im-issue-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.im-issue {
  display: grid;
  grid-template-columns: 7px minmax(0, 1fr) auto;
  align-items: baseline;
  column-gap: 10px;
  padding: 6px 0;
  font-size: 13px;
  color: var(--text-secondary, var(--text));
}
.im-issue i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  transform: translateY(-1px);
}
.im-issue.is-error i {
  background: #fb7185;
  box-shadow: 0 0 8px rgba(251, 113, 133, 0.6);
}
.im-issue.is-warn i {
  background: #fbbf24;
}
.im-issue-where {
  font-size: 12px;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.im-issues-more {
  margin-top: 6px;
  padding: 3px 0;
  font-size: 12px;
  color: var(--muted);
  background: transparent;
}
.im-issues-more:hover {
  color: var(--text);
}
/* 完成 / 失败 */
.im-result {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 26px 18px 22px;
  border-radius: 16px;
  text-align: center;
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.im-result.is-ok {
  background:
    radial-gradient(320px 150px at 50% 0%, rgba(52, 211, 153, 0.16), transparent 80%),
    var(--sheet-surface);
}
.im-result.is-error {
  background:
    radial-gradient(320px 150px at 50% 0%, rgba(244, 63, 94, 0.14), transparent 80%),
    var(--sheet-surface);
}
.im-result-ico {
  width: 50px;
  height: 50px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  font-size: 22px;
  font-weight: 800;
  color: #fff;
}
.im-result.is-ok .im-result-ico {
  background: linear-gradient(160deg, #34d399, #059669);
  box-shadow: 0 12px 30px -10px #10b981;
}
.im-result.is-error .im-result-ico {
  background: linear-gradient(160deg, #fb7185, #e11d48);
  box-shadow: 0 12px 30px -10px #f43f5e;
}
.im-result-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--text);
}
.im-result-detail {
  max-width: 440px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--muted);
}
.im-result-stats {
  justify-content: center;
  gap: 8px 34px;
  margin: 4px 0 2px;
}
.im-result-stats .import-stat {
  align-items: center;
}
.im-result-stats .import-stat-value {
  font-size: 28px;
}
.im-result-meta {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 4px 16px;
  font-size: 12px;
  color: var(--text-faint);
}
.im-foot-hint {
  margin-right: auto;
  align-self: center;
  font-size: 12px;
  color: var(--text-faint);
}
@media (max-width: 767px) {
  .im-step:not(.is-current, .is-busy, .is-error) .im-step-label {
    display: none;
  }
  .im-file {
    flex-wrap: wrap;
  }
  .im-file-change {
    margin-left: 52px;
  }
  .im-foot-hint {
    flex-basis: 100%;
    margin: 0 0 6px;
  }
  .im-issue {
    grid-template-columns: 7px minmax(0, 1fr);
    row-gap: 2px;
  }
  .im-issue-where {
    grid-column: 2;
    white-space: normal;
  }
}
@media (prefers-reduced-motion: reduce) {
  .im-step.is-busy .im-step-dot,
  .im-pulse,
  .im-bar.is-indeterminate i {
    animation: none;
  }
}
</style>
