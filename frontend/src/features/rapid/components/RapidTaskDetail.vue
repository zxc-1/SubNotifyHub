<script setup lang="ts">
// features/rapid/components/RapidTaskDetail.vue —— 秒传任务详情抽屉

import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import Drawer from '@/components/Drawer.vue'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useRapidStore } from '../store'
import {
  attemptPhaseLabel,
  canCancel,
  canConfirm,
  canRetry,
  formatBytes,
  formatDateTime,
  isByteProgressTask,
  materialModeLabel,
  progressPercent,
  sourceLabel,
  sourceStageLabel,
  statusMeta,
  targetLabel,
  taskSummary,
  transferModeLabel,
  userFacingError,
} from '../utils'

const store = useRapidStore()
const toast = useToast()
const { confirm } = useConfirm()
const { drawer } = storeToRefs(store)

const task = computed(() => drawer.value.task)
const batch = computed(() => drawer.value.batch)
const attempts = computed(() => drawer.value.attempts)
const busy = ref(false)

const title = computed(() => {
  const current = task.value
  if (!current) return '任务详情'
  const path = current.source_path || current.source_identity || current.task_id
  const parts = path.split('/').filter(Boolean)
  return parts.length ? parts[parts.length - 1] : path
})

const meta = computed(() => statusMeta(task.value ? String(task.value.status) : ''))
const summary = computed(() =>
  task.value
    ? taskSummary(task.value)
    : { result: '暂无任务', detail: '', next: null, tone: 'pending' as const },
)
const chipClass = computed(() => {
  const tone = meta.value.tone
  if (tone === 'success') return 'success'
  if (tone === 'failed') return 'error'
  if (tone === 'running') return 'info'
  if (tone === 'waiting' || tone === 'skipped') return 'warning'
  return ''
})
const percent = computed(() =>
  task.value ? progressPercent(task.value.progress_bytes, task.value.total_bytes) : 0,
)
const showProgress = computed(
  () => !!task.value && isByteProgressTask(String(task.value.status)) && task.value.total_bytes > 0,
)

const rows = computed(() => {
  const current = task.value
  if (!current) return [] as Array<{ k: string; v: string }>
  const out: Array<{ k: string; v: string }> = [
    { k: '来源类型', v: sourceLabel(current.source_type) },
    { k: '来源平台', v: current.provider || '—' },
    { k: '来源路径', v: current.source_path || current.source_identity || '—' },
    { k: '目标类型', v: targetLabel(current.target_type) },
    { k: '目标目录', v: current.target_cid || '—' },
  ]
  if (current.total_bytes > 0) out.push({ k: '文件大小', v: formatBytes(current.total_bytes) })
  if (current.transfer_mode && current.transfer_mode !== 'reject') {
    out.push({ k: '处理方式', v: transferModeLabel(current.transfer_mode) })
  }
  out.push({ k: '创建时间', v: formatDateTime(current.created_at) })
  out.push({ k: '更新时间', v: formatDateTime(current.updated_at) })
  return out
})

const technicalRows = computed(() => {
  const current = task.value
  if (!current) return [] as Array<{ k: string; v: string }>
  const out: Array<{ k: string; v: string }> = [
    { k: 'task_id', v: current.task_id },
    { k: 'source_identity', v: current.source_identity || '—' },
    { k: 'transfer_mode', v: current.transfer_mode || '—' },
    { k: 'material_mode', v: current.material_mode || '—' },
    { k: 'source_stage', v: current.source_stage || '—' },
  ]
  if (current.pending_reason) out.push({ k: 'pending_reason', v: current.pending_reason })
  if (current.pending_name) out.push({ k: 'pending_name', v: current.pending_name })
  if (current.error_code) out.push({ k: 'error_code', v: current.error_code })
  if (current.error_message) out.push({ k: 'error_message', v: current.error_message })
  return out
})

const showRetry = computed(() => !!task.value && canRetry(String(task.value.status)))
const showCancel = computed(() => !!task.value && canCancel(String(task.value.status)))
const showConfirm = computed(() => !!task.value && canConfirm(String(task.value.status)))
const confirmLabel = computed(() =>
  task.value?.pending_reason === 'upload_fallback' ? '确认真实上传' : '确认继续处理',
)

async function onRetry(): Promise<void> {
  if (!task.value) return
  busy.value = true
  try {
    await store.retryTask(task.value.task_id)
    toast.success('已重新发起任务')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重试失败')
  } finally {
    busy.value = false
  }
}

async function onConfirm(): Promise<void> {
  const current = task.value
  if (!current) return
  const uploadFallback = current.pending_reason === 'upload_fallback'
  const ok = await confirm({
    title: uploadFallback ? '确认真实上传？' : '确认继续处理？',
    message: uploadFallback
      ? '秒传未命中，确认后会从源网盘读取文件并上传到 115。会消耗带宽并可能需要较长时间。'
      : '确认后任务将继续处理该大文件，可能需要较长时间。',
    okText: uploadFallback ? '确认上传' : '确认继续',
  })
  if (!ok) return
  busy.value = true
  try {
    await store.confirmTask(current.task_id)
    toast.success('已确认，任务将继续处理')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '确认失败')
  } finally {
    busy.value = false
  }
}

async function onCancel(): Promise<void> {
  if (!task.value) return
  const ok = await confirm({
    title: '取消该任务？',
    message: '已在传输中的任务将尽力中止。',
    okText: '取消任务',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  try {
    await store.cancelTask(task.value.task_id)
    toast.success('已请求取消')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '取消失败')
  } finally {
    busy.value = false
  }
}

async function onBatchRetry(): Promise<void> {
  if (!batch.value) return
  busy.value = true
  try {
    await store.retryBatch(batch.value.batch_id)
    toast.success('已重试批量失败项')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量重试失败')
  } finally {
    busy.value = false
  }
}

async function onBatchCancel(): Promise<void> {
  if (!batch.value) return
  const ok = await confirm({
    title: '取消整个批量任务？',
    message: '将取消该批量下所有未完成子任务。',
    okText: '取消批量',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  try {
    await store.cancelBatch(batch.value.batch_id)
    toast.success('已请求取消批量')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量取消失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Drawer
    :open="drawer.open"
    :title="title"
    mobile="fullscreen"
    :dismissible="!busy"
    @close="store.closeDrawer()"
  >
    <template v-if="task">
      <div class="rapid-result-summary" :class="`is-${summary.tone}`">
        <div class="rapid-result-status">
          <span class="chip" :class="chipClass">{{ meta.label }}</span>
        </div>
        <div class="rapid-result-line">
          <span class="rapid-result-label">当前结果</span>
          <strong>{{ summary.result }}</strong>
        </div>
        <p class="rapid-result-detail">{{ summary.detail }}</p>
        <div v-if="summary.next" class="rapid-result-next">
          <span class="rapid-result-label">下一步</span>
          <strong>{{ summary.next }}</strong>
        </div>
        <div v-if="showProgress" class="rapid-result-progress">
          <div class="rapid-progress-track">
            <div class="rapid-progress-fill" :style="{ width: percent + '%' }" />
          </div>
          <span class="rapid-progress-text">
            {{ formatBytes(task.progress_bytes) }} / {{ formatBytes(task.total_bytes) }}（{{
              percent
            }}%）
          </span>
        </div>
      </div>

      <div class="rapid-detail-rows">
        <div v-for="row in rows" :key="row.k" class="rapid-detail-row">
          <span class="rapid-detail-k">{{ row.k }}</span>
          <span class="rapid-detail-v">{{ row.v }}</span>
        </div>
      </div>

      <div
        v-if="task.status === 'failed' && (task.error_code || task.error_message)"
        class="rapid-detail-error"
      >
        <div class="rapid-detail-error-title">任务未完成</div>
        <div class="rapid-err-msg">
          {{ userFacingError(task.error_code, task.error_message) }}
        </div>
      </div>

      <div v-if="attempts.length" class="rapid-attempts-block">
        <div class="rapid-detail-error-title">处理记录</div>
        <ol class="rapid-attempts-list">
          <li v-for="(attempt, index) in attempts" :key="index" class="rapid-attempt-item">
            <div class="rapid-attempt-head">
              <span>{{ attemptPhaseLabel(attempt.phase) }}</span>
              <span v-if="attempt.run_no > 1" class="rapid-attempt-run"
                >第 {{ attempt.run_no }} 次</span
              >
            </div>
            <div class="rapid-attempt-meta">
              <span>{{ transferModeLabel(attempt.transfer_mode) }}</span>
              <span> · {{ materialModeLabel(attempt.material_mode) }}</span>
              <span> · {{ sourceStageLabel(attempt.source_stage) }}</span>
            </div>
            <div v-if="attempt.error_code" class="rapid-attempt-err">
              {{ userFacingError(attempt.error_code, attempt.error_message) }}
            </div>
          </li>
        </ol>
      </div>

      <details class="rapid-tech-details">
        <summary>技术详情</summary>
        <div class="rapid-tech-content">
          <div class="rapid-tech-rows">
            <div v-for="row in technicalRows" :key="row.k" class="rapid-detail-row">
              <code class="rapid-detail-k">{{ row.k }}</code>
              <code class="rapid-detail-v">{{ row.v }}</code>
            </div>
          </div>
          <div v-if="attempts.length" class="rapid-tech-attempts">
            <div class="rapid-detail-error-title">原始尝试记录</div>
            <div v-for="(attempt, index) in attempts" :key="index" class="rapid-tech-attempt">
              <div>
                <code>{{ attempt.phase || '—' }}</code>
              </div>
              <div>
                transfer_mode: <code>{{ attempt.transfer_mode || '—' }}</code>
              </div>
              <div>
                material_mode: <code>{{ attempt.material_mode || '—' }}</code>
              </div>
              <div>
                source_stage: <code>{{ attempt.source_stage || '—' }}</code>
              </div>
              <div v-if="attempt.reason">
                reason: <code>{{ attempt.reason }}</code>
              </div>
              <div v-if="attempt.error_code">
                error_code: <code>{{ attempt.error_code }}</code>
              </div>
              <div v-if="attempt.error_message">
                error_message: <code>{{ attempt.error_message }}</code>
              </div>
            </div>
          </div>
        </div>
      </details>

      <div v-if="batch" class="rapid-batch-block">
        <div class="rapid-detail-error-title">所属批量 · {{ batch.batch_id }}</div>
        <div class="rapid-batch-counts">
          <span class="chip success">成功 {{ batch.success_count }}</span>
          <span class="chip error">失败 {{ batch.failed_count }}</span>
          <span class="chip warning">跳过 {{ batch.skipped_count }}</span>
          <span class="chip info">进行 {{ batch.running_count }}</span>
          <span class="chip">发现 {{ batch.discovered_count }}</span>
        </div>
        <div class="rapid-task-actions" style="margin-top: 10px">
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            :disabled="busy"
            @click="onBatchRetry"
          >
            重试失败项
          </button>
          <button
            type="button"
            class="btn btn-danger btn-sm"
            :disabled="busy"
            @click="onBatchCancel"
          >
            取消批量
          </button>
        </div>
      </div>
      <div v-else-if="drawer.loading" class="empty-state"><p>加载批量信息…</p></div>
      <div v-else-if="drawer.error" class="empty-state">
        <p>{{ drawer.error }}</p>
      </div>
    </template>
    <template v-else>
      <div class="empty-state"><p>无数据</p></div>
    </template>

    <template #footer>
      <button
        v-if="showConfirm"
        type="button"
        class="btn btn-primary btn-sm"
        :disabled="busy"
        @click="onConfirm"
      >
        {{ confirmLabel }}
      </button>
      <button
        v-if="showRetry"
        type="button"
        class="btn btn-secondary btn-sm"
        :disabled="busy"
        @click="onRetry"
      >
        重试任务
      </button>
      <button
        v-if="showCancel"
        type="button"
        class="btn btn-danger btn-sm"
        :disabled="busy"
        @click="onCancel"
      >
        取消任务
      </button>
      <button
        type="button"
        class="btn btn-ghost btn-sm"
        :disabled="busy"
        @click="store.closeDrawer()"
      >
        关闭
      </button>
    </template>
  </Drawer>
</template>
