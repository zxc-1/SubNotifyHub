<script setup lang="ts">
// features/rapid/components/RapidTaskDetail.vue —— 秒传任务详情抽屉
// 视觉复用 dedup 的 .dedup-drawer 体系；Teleport 到 body 并外包 .legacy-page-dedup 命中命名空间 CSS。

import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import Icon from '@/components/Icon.vue'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDialogA11y } from '@/composables/useDialogA11y'
import { useRapidStore } from '../store'
import {
  canCancel,
  canRetry,
  formatBytes,
  formatDateTime,
  progressPercent,
  sourceLabel,
  statusMeta,
  targetLabel,
  translateError,
} from '../utils'

const store = useRapidStore()
const toast = useToast()
const { confirm } = useConfirm()
const { drawer } = storeToRefs(store)

const task = computed(() => drawer.value.task)
const batch = computed(() => drawer.value.batch)
const attempts = computed(() => drawer.value.attempts)
const busy = ref(false)

const drawerRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => drawer.value.open,
  container: drawerRef,
  onClose: () => {
    if (!busy.value) store.closeDrawer()
  },
})

const title = computed(() => {
  const t = task.value
  if (!t) return '任务详情'
  const p = t.source_path || t.source_identity || t.task_id
  const parts = p.split('/').filter(Boolean)
  return parts.length ? parts[parts.length - 1] : p
})
const meta = computed(() => statusMeta(task.value ? String(task.value.status) : ''))
const percent = computed(() =>
  task.value ? progressPercent(task.value.progress_bytes, task.value.total_bytes) : 0,
)

// 任务字段明细（label → value）
const rows = computed(() => {
  const t = task.value
  if (!t) return [] as Array<{ k: string; v: string }>
  const out: Array<{ k: string; v: string }> = [
    { k: '任务 ID', v: t.task_id },
    { k: '来源类型', v: sourceLabel(t.source_type) },
    { k: '来源平台', v: t.provider || '—' },
    { k: '来源路径', v: t.source_path || t.source_identity || '—' },
    { k: '目标类型', v: targetLabel(t.target_type) },
    { k: '目标目录(cid)', v: t.target_cid || '—' },
  ]
  if (t.transfer_mode) out.push({ k: '传输模式', v: t.transfer_mode })
  if (t.material_mode) out.push({ k: '素材模式', v: t.material_mode })
  if (t.source_stage) out.push({ k: '来源阶段', v: t.source_stage })
  out.push({ k: '创建时间', v: formatDateTime(t.created_at) })
  out.push({ k: '更新时间', v: formatDateTime(t.updated_at) })
  return out
})

const showRetry = computed(() => !!task.value && canRetry(String(task.value.status)))
const showCancel = computed(() => !!task.value && canCancel(String(task.value.status)))

function onBackdropClick(): void {
  if (!busy.value) store.closeDrawer()
}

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
  <Teleport to="body">
    <div class="legacy-page legacy-page-dedup">
      <div class="dedup-drawer-backdrop" :class="{ open: drawer.open }" @click="onBackdropClick" />
      <aside
        ref="drawerRef"
        class="dedup-drawer"
        :class="{ open: drawer.open }"
        :aria-hidden="drawer.open ? 'false' : 'true'"
        role="dialog"
        aria-modal="true"
        tabindex="-1"
      >
        <div class="dedup-drawer-header">
          <div class="dedup-drawer-title">{{ title }}</div>
          <button class="icon-btn" type="button" aria-label="关闭" @click="store.closeDrawer()">
            <Icon name="x" :size="16" />
          </button>
        </div>

        <div class="dedup-drawer-body">
          <template v-if="task">
            <div class="dedup-drawer-summary">
              <div>
                <span
                  class="chip"
                  :class="
                    meta.tone === 'success'
                      ? 'success'
                      : meta.tone === 'failed'
                        ? 'error'
                        : meta.tone === 'running'
                          ? 'info'
                          : meta.tone === 'skipped'
                            ? 'warning'
                            : ''
                  "
                  >{{ meta.label }}</span
                >
              </div>
              <div v-if="task.total_bytes > 0" style="margin-top: 8px">
                进度 <b>{{ percent }}%</b> · {{ formatBytes(task.progress_bytes) }} /
                {{ formatBytes(task.total_bytes) }}
              </div>
            </div>

            <div class="rapid-detail-rows">
              <div v-for="r in rows" :key="r.k" class="rapid-detail-row">
                <span class="rapid-detail-k">{{ r.k }}</span>
                <span class="rapid-detail-v">{{ r.v }}</span>
              </div>
            </div>

            <div v-if="task.error_code || task.error_message" class="rapid-detail-error">
              <div class="rapid-detail-error-title">错误信息</div>
              <div v-if="task.error_code" class="rapid-err-code">{{ task.error_code }}</div>
              <div class="rapid-err-msg">
                {{ translateError(task.error_code, task.error_message) }}
              </div>
            </div>

            <!-- 尝试轨迹 -->
            <div v-if="attempts.length" class="rapid-attempts-block">
              <div class="rapid-detail-error-title">尝试轨迹</div>
              <ol class="rapid-attempts-list">
                <li v-for="(a, i) in attempts" :key="i" class="rapid-attempt-item">
                  <div class="rapid-attempt-head">
                    <span class="chip">{{ a.phase || a.transfer_mode }}</span>
                    <span v-if="a.run_no > 1" class="rapid-attempt-run">#{{ a.run_no }}</span>
                  </div>
                  <div class="rapid-attempt-meta">
                    <span>{{ a.transfer_mode }}</span>
                    <span v-if="a.source_stage"> · {{ a.source_stage }}</span>
                    <span v-if="a.material_mode"> · {{ a.material_mode }}</span>
                  </div>
                  <div v-if="a.error_code" class="rapid-attempt-err">
                    {{ a.error_code }}<span v-if="a.error_message"> · {{ a.error_message }}</span>
                  </div>
                </li>
              </ol>
            </div>

            <!-- 批量聚合 -->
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
        </div>

        <div class="dedup-drawer-footer">
          <div class="dedup-drawer-action-bar">
            <div class="row">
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
            </div>
          </div>
        </div>
      </aside>
    </div>
  </Teleport>
</template>
