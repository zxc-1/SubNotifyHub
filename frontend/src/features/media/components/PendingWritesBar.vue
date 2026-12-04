<script setup lang="ts">
// features/media/components/PendingWritesBar.vue —— 刷新前发出、没收到结果的写请求（设计 4.3）
// 挂在顶栏下面，所有页面都看得到。只列上次页面留下的：本页新出的结果未知由详情抽屉、调度条就地处理。
// 原样重发用同一个幂等键，后端返回第一次的结果，不会重复执行；含密码、验证码、分享链接的请求
// 没落盘请求体，只能去任务中心核对。
import { inject, reactive } from 'vue'
import { useRouter } from 'vue-router'
import Button from '@/components/Button.vue'
import { describeMediaError } from '@/api/media/errors'
import {
  WriteOutcomeUnknownError,
  forgetPending,
  resendPending,
  restoredPending,
  type PendingWrite,
} from '@/api/media/request'
import { API_KEY } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { toastReceipt, type ReceiptAction } from '../receipt'

// 外壳级组件：没注入 ApiClient 的单测里也会挂上，这时只是没有可重发的条目，不报错
const api = inject(API_KEY, null)
const router = useRouter()
const toast = useToast()
const busy = reactive(new Set<string>())

function openJob(jobId: string): void {
  void router.push({ path: '/admin/tasks', query: { job: jobId } })
}

function kindOf(path: string): ReceiptAction {
  const last = path.split('/').pop()
  return last === 'cancel' || last === 'retry' || last === 'resume' || last === 'priority'
    ? last
    : 'run'
}

function isReceipt(value: unknown): value is { job_id: string; state: string; created?: boolean } {
  const v = value as { job_id?: unknown; state?: unknown } | null
  return typeof v?.job_id === 'string' && typeof v.state === 'string'
}

function ago(createdAt: number): string {
  const min = Math.floor((Date.now() - createdAt) / 60_000)
  if (min < 1) return '刚才'
  if (min < 60) return `${min} 分钟前`
  return `${Math.floor(min / 60)} 小时前`
}

async function resend(entry: PendingWrite): Promise<void> {
  if (!api) return
  busy.add(entry.key)
  try {
    const result = await resendPending(api, entry)
    if (isReceipt(result))
      toastReceipt(
        toast,
        entry.description,
        kindOf(entry.path),
        { created: true, ...result },
        openJob,
      )
    else toast.success(`${entry.description}：已生效`)
  } catch (err) {
    if (err instanceof WriteOutcomeUnknownError)
      toast.warn(`${entry.description}：还是没收到结果，稍后再试（仍用同一个请求）`)
    else toast.error(failureText(entry, err))
  } finally {
    busy.delete(entry.key)
  }
}

/** 被限流（429）是后端明确的答复：这次重发没有执行，条目随之去掉，提示里写清楚要等多久 */
function failureText(entry: PendingWrite, err: unknown): string {
  const view = describeMediaError(err)
  const base = `${entry.description}：${view.message}`
  return view.retryAfterSeconds
    ? `${base}，这次没有执行，${view.retryAfterSeconds} 秒后再操作`
    : base
}
</script>

<template>
  <section
    v-if="restoredPending.length > 0"
    class="pending-writes"
    data-test="pending-writes"
    role="status"
    aria-live="polite"
  >
    <p class="pending-writes-title">
      有 {{ restoredPending.length }} 个操作结果未确认
      <small>刷新页面前已经发出，但没收到结果，不确定是否已经生效。</small>
    </p>
    <ul class="pending-writes-list">
      <li v-for="entry in restoredPending" :key="entry.key" :data-pending="entry.key">
        <span class="pending-writes-desc">{{ entry.description }}</span>
        <span class="pending-writes-when">{{ ago(entry.createdAt) }}</span>
        <span v-if="entry.sensitive" class="pending-writes-note">
          含敏感信息，不能原样重发，
          <RouterLink to="/admin/tasks">到任务中心核对</RouterLink>
        </span>
        <span class="pending-writes-actions">
          <Button
            v-if="!entry.sensitive"
            size="sm"
            variant="secondary"
            data-action="resend"
            :disabled="busy.has(entry.key)"
            @click="resend(entry)"
          >
            用同一个请求再试
          </Button>
          <Button size="sm" variant="ghost" data-action="dismiss" @click="forgetPending(entry.key)">
            我已核对
          </Button>
        </span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.pending-writes {
  max-width: 1400px;
  margin: 10px auto 0;
  padding: 10px 16px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--state-warning) 40%, transparent);
  background: color-mix(in srgb, var(--state-warning) 8%, var(--bg-elev, rgba(14, 14, 18, 0.72)));
  backdrop-filter: blur(16px) saturate(1.3);
  -webkit-backdrop-filter: blur(16px) saturate(1.3);
  font-size: 13px;
  color: var(--text);
}
.pending-writes-title {
  margin: 0 0 6px;
  font-weight: 600;
  color: var(--state-warning);
}
.pending-writes-title small {
  margin-left: 8px;
  font-weight: 400;
  color: var(--muted);
}
.pending-writes-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pending-writes-list li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
}
.pending-writes-desc {
  font-weight: 500;
}
.pending-writes-when,
.pending-writes-note {
  color: var(--muted);
}
.pending-writes-note a {
  color: var(--accent);
}
.pending-writes-actions {
  display: flex;
  gap: 8px;
  margin-left: auto;
}
@media (max-width: 768px) {
  .pending-writes {
    margin: 10px 12px 0;
  }
  .pending-writes-title small {
    display: block;
    margin: 2px 0 0;
  }
}
</style>
