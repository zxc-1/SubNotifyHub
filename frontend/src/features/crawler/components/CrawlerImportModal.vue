<script setup lang="ts">
// components/CrawlerImportModal.vue —— NSFW 数据导入向导
// 状态机：idle -> previewing -> previewReady/previewBlocked/previewError
//          -> submitting -> polling -> done/applyError
// preview 走 ApiClient 受控 XHR 上传（带进度/可取消）；apply 建后台 job；
// polling 用 setInterval 拉 jobStatus 直到终态。submitting/polling 期间锁关闭并 emit busy-change。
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

const busy = computed(() => state.value === 'submitting' || state.value === 'polling')
const dismissible = computed(() => !busy.value)
const canConfirm = computed(() => state.value === 'previewReady')

const previewErrors = computed<ImportIssue[]>(() => preview.value?.errors ?? [])
const previewWarnings = computed<ImportIssue[]>(() => preview.value?.warnings ?? [])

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
    const res = await api.imports.preview(file, {
      signal: controller.signal,
      onProgress: (loaded, total) => {
        uploadLoaded.value = loaded
        uploadTotal.value = total
      },
    })
    previewAbort = null
    preview.value = res
    state.value = res.errors && res.errors.length > 0 ? 'previewBlocked' : 'previewReady'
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
    startPolling(queued.job_id)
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

function startPolling(jobId: string): void {
  stopPolling()
  pollTimer = setInterval(() => void pollOnce(jobId), POLL_INTERVAL_MS)
  void pollOnce(jobId)
}

async function pollOnce(jobId: string): Promise<void> {
  try {
    const j = await api.imports.jobStatus(jobId)
    pollFailures = 0
    pollRetrying.value = false
    job.value = j
    if (j.status === 'succeeded') {
      stopPolling()
      state.value = 'done'
      emit('imported')
    } else if (j.status === 'failed') {
      stopPolling()
      errorMessage.value = j.error?.message ?? '导入失败'
      // job 失败（备份失败、commit rollback 等）属于可恢复：保留 import_id 供重试。
      applyRetryable.value = true
      state.value = 'applyError'
    }
  } catch (err) {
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

      <div v-if="state === 'idle' || state === 'previewReady' || state === 'previewBlocked' || state === 'previewError'" class="import-file-group">
        <label class="form-label" for="importFileInput">选择要导入的文件（public.db / nsfw.db / CSV）</label>
        <input
          id="importFileInput"
          data-test="import-file"
          type="file"
          accept=".db,.sqlite,.sqlite3,.csv"
          @change="onFileChange"
        />
      </div>

      <div v-if="state === 'previewing'" aria-live="polite">
        预检中…
        <span v-if="uploadTotal">（{{ uploadLoaded }}/{{ uploadTotal }}）</span>
      </div>

      <div v-if="preview && (state === 'previewReady' || state === 'previewBlocked')" class="import-stats" aria-live="polite">
        <span>新增 {{ preview.insert_rows }}</span>
        <span>更新 {{ preview.update_rows }}</span>
        <span>跳过 {{ preview.skip_rows }}</span>
        <span>陈旧 {{ preview.stale_rows }}</span>
        <span>冲突 {{ preview.conflict_rows }}</span>
      </div>

      <ul v-if="previewWarnings.length" class="import-warnings" aria-live="polite">
        <li v-for="(w, i) in previewWarnings" :key="'w' + i">{{ w.message }}</li>
      </ul>

      <ul v-if="state === 'previewBlocked'" class="import-errors" role="alert">
        <li v-for="(er, i) in previewErrors" :key="'e' + i">{{ er.message }}</li>
      </ul>

      <div v-if="state === 'previewError'" role="alert">预检失败：{{ errorMessage }}</div>

      <div v-if="state === 'submitting'" aria-live="polite">提交中…</div>

      <div v-if="state === 'polling'" aria-live="polite">
        <template v-if="!job || job.status === 'queued' || !job.phase">已提交，等待导入 worker…</template>
        <template v-else>
          <span v-if="job.phase === 'reading'">正在读取</span>
          <span v-else-if="job.phase === 'backup'">正在备份</span>
          <span v-else-if="job.phase === 'committing'">正在写入</span>
          <span v-if="job.total_rows"> {{ job.progress_rows }}/{{ job.total_rows }}</span>
          <progress
            :value="job.total_rows ? job.progress_rows : undefined"
            :max="job.total_rows ?? undefined"
          />
        </template>
        <div v-if="pollRetrying" data-test="import-poll-retry" class="import-poll-retry">
          轮询暂时失败，正在重试…
        </div>
      </div>

      <div v-if="state === 'done'" class="import-done" aria-live="polite">
        <p>导入完成</p>
        <button type="button" class="btn btn-secondary" data-test="import-next" @click="chooseAnother">
          继续导入下一份
        </button>
      </div>

      <div v-if="state === 'applyError'" role="alert">
        导入失败：{{ errorMessage }}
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
  gap: var(--space-3);
}
.import-stats {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.import-errors {
  color: var(--danger, #e5484d);
}
</style>
