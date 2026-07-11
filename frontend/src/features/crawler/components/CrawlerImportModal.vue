<script setup lang="ts">
// components/CrawlerImportModal.vue —— NSFW 数据导入向导
// 状态机：idle -> previewing -> previewReady/previewBlocked/previewError
//          -> submitting -> polling -> done/applyError
// preview 与 apply 都走后台 job + 前端轮询：preview 上传（受控 XHR 带进度/可取消）后拿到 queued
// preview job，轮询 jobStatus 到终态取 job.preview；apply 提交 import_id 建后台 job 同样轮询。
// 两者复用同一轮询器（startPolling/pollOnce mode 分派），仅终态处理不同。
// previewing/submitting/polling 期间视 busy，锁关闭并 emit busy-change。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import { useCrawlerApi } from '@/features/crawler/api'
import type { ImportPreview, ImportJob, ImportIssue } from '@/features/crawler/api'
import { AbortError, ApiError } from '@/api/errors'

type ImportState =
  | 'idle'
  | 'previewing'
  | 'previewReady'
  | 'previewBlocked'
  | 'previewError'
  | 'submitting'
  | 'polling'
  | 'done'
  | 'applyError'

const POLL_INTERVAL_MS = 1500
const MAX_POLL_TRANSFER_FAILURES = 5

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; imported: []; 'busy-change': [boolean] }>()

const api = useCrawlerApi()

const state = ref<ImportState>('idle')
const preview = ref<ImportPreview | null>(null)
const job = ref<ImportJob | null>(null)
const errorMessage = ref<string>('')
const uploadLoaded = ref(0)
const uploadTotal = ref<number | null>(null)
// applyError 是否可重试：job failed / 备份失败 / 提交回滚 / 连续轮询失败达阈值 -> 可重试（复用同一 import_id）；
// IMPORT_JOB_NOT_FOUND / 会话过期 / 401 / 其它业务 4xx -> 不可重试，只能重新选择文件。
const applyRetryable = ref(false)
// 轮询传输抖动（未达阈值）时置真，展示「正在重试」可见提示；任意一次成功响应清零。
const pollRetrying = ref(false)

let previewAbort: AbortController | null = null
let pollTimer: ReturnType<typeof setInterval> | null = null
let pollFailures = 0

// busy：submitting/apply 轮询期锁 modal；preview 轮询期（job 已建、后台跑分类）也锁，
// 避免离开丢 job 引用。preview 上传阶段（job 未建）仍可取消关闭，不算 busy。
const busy = computed(
  () => state.value === 'submitting' || state.value === 'polling' || (state.value === 'previewing' && job.value !== null),
)
const dismissible = computed(() => !busy.value)
const canConfirm = computed(() => state.value === 'previewReady')

const previewErrors = computed<ImportIssue[]>(() => preview.value?.errors ?? [])
const previewWarnings = computed<ImportIssue[]>(() => preview.value?.warnings ?? [])

// 上传进度百分比：总大小未知时返回 null（展示不确定态）。
const uploadPct = computed<number | null>(() => {
  if (!uploadTotal.value || uploadTotal.value <= 0) return null
  return Math.min(100, Math.round((uploadLoaded.value / uploadTotal.value) * 100))
})

// job 行进度百分比：reading 早期 total_rows 未知时返回 null（进度条走不确定动画）。
const jobPct = computed<number | null>(() => {
  const j = job.value
  if (!j || !j.total_rows || j.total_rows <= 0) return null
  return Math.min(100, Math.round((j.progress_rows / j.total_rows) * 100))
})

// 阶段文案：queued / 无 phase 时统一显示等待 worker。
const phaseLabel = computed(() => {
  const j = job.value
  if (!j || j.status === 'queued' || !j.phase) return '已提交，等待导入 worker…'
  if (j.phase === 'reading') return '正在读取'
  if (j.phase === 'analyzing') return '正在分析'
  if (j.phase === 'backup') return '正在备份'
  if (j.phase === 'committing') return '正在写入'
  return '处理中…'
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

// 关闭时若正在上传预检，abort 请求。
watch(
  () => props.open,
  (open) => {
    if (!open) {
      abortPreview()
      stopPolling()
      if (!busy.value) state.value = 'idle'
    }
  },
)

function abortPreview(): void {
  if (previewAbort) {
    previewAbort.abort()
    previewAbort = null
  }
}

function stopPolling(): void {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function resetForNewFile(): void {
  abortPreview()
  stopPolling()
  preview.value = null
  job.value = null
  errorMessage.value = ''
  pollFailures = 0
  uploadLoaded.value = 0
  uploadTotal.value = null
  applyRetryable.value = false
  pollRetrying.value = false
}

async function onFileChange(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  resetForNewFile()

  state.value = 'previewing'
  const controller = new AbortController()
  previewAbort = controller
  try {
    // preview 现在走后台 job：上传完拿到 queued preview job，随后轮询到终态。
    const queued = await api.imports.preview(file, {
      signal: controller.signal,
      onProgress: (loaded, total) => {
        uploadLoaded.value = loaded
        uploadTotal.value = total
      },
    })
    previewAbort = null
    job.value = queued
    pollFailures = 0
    pollRetrying.value = false
    startPolling(queued.job_id, 'preview')
  } catch (err) {
    previewAbort = null
    if (err instanceof AbortError) return // 用户取消，静默
    errorMessage.value = err instanceof Error ? err.message : '预检失败'
    state.value = 'previewError'
  }
}

async function onConfirm(): Promise<void> {
  if (!canConfirm.value) return
  await submitApply()
}

// 提交 apply 并进入轮询。onConfirm 与 retryImport 共用；不经 canConfirm 门禁，
// 以便可恢复 applyError 能复用同一 import_id 重新提交。
async function submitApply(): Promise<void> {
  if (!preview.value) return
  state.value = 'submitting'
  pollRetrying.value = false
  try {
    const queued = await api.imports.apply({ import_id: preview.value.import_id, confirm: true })
    job.value = queued
    state.value = 'polling'
    pollFailures = 0
    startPolling(queued.job_id, 'apply')
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '提交失败'
    // 建 job 失败也要按业务错误分层：会话/认证/4xx 合同错误不可复用原 import_id。
    if (err instanceof ApiError) {
      applyRetryable.value =
        err.status >= 500 &&
        err.code !== 'IMPORT_PREVIEW_EXPIRED' &&
        err.code !== 'IMPORT_JOB_NOT_FOUND'
    } else {
      // 网络/超时这类传输错误可恢复：允许复用 import_id 重新提交。
      applyRetryable.value = true
    }
    state.value = 'applyError'
  }
}

// 轮询模式：preview job（分类）与 apply job（写入）复用同一轮询器与传输抖动重试，
// 仅终态处理不同——preview 成功回 previewReady/previewBlocked，apply 成功进 done。
type PollMode = 'preview' | 'apply'

function startPolling(jobId: string, mode: PollMode): void {
  stopPolling()
  pollTimer = setInterval(() => void pollOnce(jobId, mode), POLL_INTERVAL_MS)
  void pollOnce(jobId, mode)
}

async function pollOnce(jobId: string, mode: PollMode): Promise<void> {
  try {
    const j = await api.imports.jobStatus(jobId)
    pollFailures = 0
    pollRetrying.value = false
    job.value = j
    if (j.status === 'succeeded') {
      stopPolling()
      if (mode === 'preview') {
        onPreviewSucceeded(j)
      } else {
        state.value = 'done'
        emit('imported')
      }
    } else if (j.status === 'failed') {
      stopPolling()
      if (mode === 'preview') {
        // preview job 失败（坏文件、schema mismatch 等）：等同预检失败，回 previewError 可重新选文件。
        errorMessage.value = j.error?.message ?? '预检失败'
        state.value = 'previewError'
      } else {
        errorMessage.value = j.error?.message ?? '导入失败'
        // apply job 失败（备份失败、commit rollback 等）属于可恢复：保留 import_id 供重试。
        applyRetryable.value = true
        state.value = 'applyError'
      }
    }
  } catch (err) {
    if (mode === 'preview') {
      onPreviewPollError(err)
      return
    }
    if (err instanceof ApiError) {
      if (err.code === 'IMPORT_JOB_NOT_FOUND' || err.code === 'IMPORT_PREVIEW_EXPIRED') {
        // 会话/预检丢失：不可复用原 import_id，只能重新选择文件。
        stopPolling()
        errorMessage.value = '导入会话已丢失，请重新上传预检'
        applyRetryable.value = false
        state.value = 'applyError'
        return
      }
      if (err.status === 401) {
        // 交给 ApiClient 未授权处理跳转登录；这里先停轮询、清 busy。
        stopPolling()
        applyRetryable.value = false
        state.value = 'applyError'
        return
      }
      if (err.status < 500) {
        // 非 401 业务 4xx：按业务错误立即处理，不可重试。
        stopPolling()
        errorMessage.value = err.message
        applyRetryable.value = false
        state.value = 'applyError'
        return
      }
    }
    // 传输抖动（NetworkError / TimeoutError / 5xx）：累计失败，达阈值才进 applyError。
    // 未达阈值时保持 polling，并展示可见「正在重试」提示。
    pollFailures += 1
    if (pollFailures >= MAX_POLL_TRANSFER_FAILURES) {
      stopPolling()
      errorMessage.value = '轮询多次失败，请重试导入'
      applyRetryable.value = true
      state.value = 'applyError'
    } else {
      pollRetrying.value = true
    }
  }
}

// preview job 成功：统计在 job.preview，回填后按有无 blocking 错误进 previewReady / previewBlocked。
function onPreviewSucceeded(j: ImportJob): void {
  const p = j.preview ?? null
  if (p === null) {
    // 后端契约保证 preview job 成功必带 preview 载荷；缺失视为异常，回 previewError 可重选。
    errorMessage.value = '预检结果缺失，请重新上传'
    state.value = 'previewError'
    return
  }
  preview.value = p
  state.value = p.errors && p.errors.length > 0 ? 'previewBlocked' : 'previewReady'
}

// preview 轮询错误：与 apply 不同，preview 只读、无写副作用，任何不可恢复错误都回 previewError
// 让用户重新选文件，不进 applyError。仅传输抖动（<5xx 阈值内）保持 polling 重试。
function onPreviewPollError(err: unknown): void {
  if (err instanceof ApiError) {
    if (err.code === 'IMPORT_JOB_NOT_FOUND' || err.code === 'IMPORT_PREVIEW_EXPIRED' || err.status === 401 || err.status < 500) {
      stopPolling()
      errorMessage.value = err.status === 401 ? '' : err.message || '预检失败'
      state.value = 'previewError'
      return
    }
  }
  // 传输抖动（NetworkError / TimeoutError / 5xx）：累计失败，达阈值回 previewError，否则保持 polling 重试。
  pollFailures += 1
  if (pollFailures >= MAX_POLL_TRANSFER_FAILURES) {
    stopPolling()
    errorMessage.value = '预检轮询多次失败，请重试'
    state.value = 'previewError'
  } else {
    pollRetrying.value = true
  }
}

// 可恢复错误：复用同一 import_id 重新提交 apply。
function retryImport(): void {
  void submitApply()
}

function chooseAnother(): void {
  resetForNewFile()
  state.value = 'idle'
}

function handleClose(): void {
  if (busy.value) return
  emit('close')
}

onBeforeUnmount(() => {
  abortPreview()
  stopPolling()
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
        <div v-if="job && job.total_rows" class="import-progress-meta">
          {{ job.progress_rows }} / {{ job.total_rows }} 行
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
        <div v-if="job && job.total_rows" class="import-progress-meta">
          {{ job.progress_rows }} / {{ job.total_rows }} 行
        </div>
        <div v-if="pollRetrying" data-test="import-poll-retry" class="import-alert import-alert-warn">
          轮询暂时失败，正在重试…
        </div>
      </div>

      <!-- 完成 -->
      <div v-if="state === 'done'" class="import-result import-result-ok" aria-live="polite">
        <span class="import-result-icon" aria-hidden="true">✓</span>
        <p class="import-result-title">导入完成</p>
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
      <button type="button" class="btn" :disabled="busy" @click="handleClose">关闭</button>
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
