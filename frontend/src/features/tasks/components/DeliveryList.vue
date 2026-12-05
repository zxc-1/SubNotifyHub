<script setup lang="ts">
// features/tasks/components/DeliveryList.vue —— 投递记录（GET /deliveries）：Emby 刷新和通知的回执
// 只有后端标了 actions.retry 的（发送前就被拒、可以重试）才给重发；结果未知只显示证据，
// 不提供重发，免得重复发送。订阅的管理通知没有 job_id，带 subscription_id。
import { ref, watch } from 'vue'
import { cooldownLeft, cooldownText } from '@/api/media/cooldown'
import { describeMediaError } from '@/api/media/errors'
import { useCursorList } from '@/api/media/pagination'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { useToast } from '@/composables/useToast'
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import type { DeliveryView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { useTasksApi, type DeliveriesQuery } from '../api'
import { useTasksStore } from '../store'
import { deliveryKindLabel, deliveryStateLabel, errorText } from '../taskView'
import { writeKey } from '../writeKeys'

defineProps<{ now: number }>()
const emit = defineEmits<{ 'open-job': [jobId: string] }>()

interface Filters {
  state: string
  kind: '' | NonNullable<DeliveriesQuery['kind']>
}
const filters = ref<Filters>({ state: '', kind: '' })

const net = useTasksApi()
const store = useTasksStore()
const toast = useToast()
const { items, hasMore, loading, loaded, total, error, reset, loadMore, retry, replace } =
  useCursorList<DeliveryView, Filters>(
    (f, cursor, signal) =>
      net.deliveries(
        { limit: 50, cursor, state: f.state || undefined, kind: f.kind || undefined },
        signal,
      ),
    { ...filters.value },
  )
void reset()
watch(filters, (f) => void reset({ ...f }), { deep: true })

const busy = ref(new Set<string>())
// 重发被限流（429）时按 Retry-After 倒计时
const resendCooldown = (d: DeliveryView) => cooldownLeft(writeKey.delivery(d.event_id))

async function resend(d: DeliveryView): Promise<void> {
  const label = deliveryKindLabel(d.kind)
  busy.value.add(d.event_id)
  try {
    await store.retryDelivery(
      { event_id: d.event_id, revision: d.revision, job_id: d.job_id },
      label,
    )
    toast.success(`已重新排队发送${label}`)
  } catch (err) {
    if (err instanceof WriteOutcomeUnknownError) toast.warn(`重发${label}：没收到结果，请稍后核对`)
    else toast.error(`重发${label}失败：${describeMediaError(err).message}`)
  } finally {
    busy.value.delete(d.event_id)
    await refreshOne(d.event_id)
  }
}

async function refreshOne(id: string): Promise<void> {
  try {
    const fresh = await net.delivery(id)
    replace((list) => list.map((x) => (x.event_id === id ? fresh : x)))
  } catch (err) {
    console.warn(`[tasks] 投递 ${id} 重读失败，列表先保留旧状态：`, err)
  }
}
</script>

<template>
  <div class="tc-deliveries">
    <div class="tc-delivery-filters">
      <select
        v-model="filters.state"
        class="m-select"
        data-filter="state"
        aria-label="按状态筛选投递"
      >
        <option value="">全部状态</option>
        <option value="pending">等待发送</option>
        <option value="dispatching">发送中</option>
        <option value="sent">已发送</option>
        <option value="partial_success">部分送达</option>
        <option value="unknown">结果未知</option>
        <option value="failed">失败</option>
        <option value="skipped">未实际发送</option>
      </select>
      <select
        v-model="filters.kind"
        class="m-select"
        data-filter="kind"
        aria-label="按类型筛选投递"
      >
        <option value="">全部类型</option>
        <option value="notify">通知</option>
        <option value="emby.refresh">Emby 刷新</option>
      </select>
    </div>

    <div v-if="error" class="tc-delivery-error-row">
      <ErrorDetail :error="error" />
      <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="retry">重试</button>
    </div>
    <ul v-if="items.length > 0" class="tc-delivery-list">
      <li
        v-for="d in items"
        :key="d.event_id"
        class="tc-delivery m-card"
        :data-delivery="d.event_id"
      >
        <div class="tc-delivery-head">
          <strong>{{ deliveryKindLabel(d.kind) }}</strong>
          <span class="tc-delivery-state" :class="`is-${d.state}`">
            {{ deliveryStateLabel(d.state, d.kind) }}
          </span>
          <time class="tc-delivery-time m-num" :datetime="d.created_at">
            {{ formatDateTime(d.created_at) }}
          </time>
        </div>
        <p class="tc-delivery-meta">
          <span v-if="d.channels.length > 0">渠道：{{ d.channels.join('、') }}</span>
          <span>尝试 {{ d.attempt_count }} 次</span>
          <button v-if="d.job_id" type="button" class="tc-link" @click="emit('open-job', d.job_id)">
            查看任务
          </button>
          <span v-else-if="d.subscription_id">订阅 {{ d.subscription_id }}</span>
        </p>
        <p
          v-if="errorText(d.error)"
          class="tc-delivery-error"
          :class="{ 'is-unknown': d.state === 'unknown' }"
        >
          {{ errorText(d.error) }}
        </p>
        <ul v-if="d.parts.length > 0" class="tc-delivery-parts">
          <li v-for="p in d.parts" :key="p.part_id">
            {{ p.channel }} · {{ deliveryStateLabel(p.state, d.kind) }}
            <code v-if="p.code">{{ p.code }}</code>
          </li>
        </ul>
        <p v-if="d.state === 'unknown'" class="tc-delivery-note">
          发送后没收到确认，不能确定对方有没有收到；为避免重复发送，这里不提供重发。
        </p>
        <div v-if="d.actions.retry" class="tc-delivery-actions">
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-primary"
            data-delivery-retry
            :disabled="busy.has(d.event_id) || resendCooldown(d) > 0"
            @click="resend(d)"
          >
            {{ cooldownText('重发', resendCooldown(d)) }}
          </button>
        </div>
      </li>
    </ul>
    <p v-else-if="loaded && !error" class="tc-empty m-card">没有符合条件的投递记录</p>
    <LoadMore
      v-if="items.length > 0"
      :has-more="hasMore"
      :loading="loading"
      :loaded="items.length"
      :total="total"
      @more="loadMore"
    />
  </div>
</template>

<style scoped>
.tc-delivery-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}
.tc-delivery-filters .m-select {
  width: auto;
}
.tc-delivery-error-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.tc-delivery-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.tc-delivery {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 16px;
  font-size: var(--fs-sm);
}
.tc-delivery-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
}
.tc-delivery-head strong {
  color: var(--m-text);
}
.tc-delivery-state.is-failed {
  color: var(--state-error);
}
/* 结果未知不是失败：和结果条的「待核实」一样用琥珀色 */
.tc-delivery-state.is-unknown,
.tc-delivery-state.is-partial_success {
  color: var(--state-warning);
}
.tc-delivery-state.is-sent {
  color: var(--state-success);
}
.tc-delivery-time {
  margin-left: auto;
  color: var(--m-text-3);
}
.tc-delivery-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin: 0;
  color: var(--m-text-3);
}
.tc-link {
  padding: 0;
  color: var(--accent);
  font: inherit;
  background: none;
  border: 0;
  cursor: pointer;
}
.tc-link:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.tc-delivery-error {
  margin: 0;
  color: var(--state-error);
  overflow-wrap: anywhere;
}
.tc-delivery-error.is-unknown {
  color: var(--state-warning);
}
.tc-delivery-parts {
  list-style: none;
  margin: 0;
  padding: 0;
  color: var(--m-text-2);
}
.tc-delivery-parts code {
  margin-left: 6px;
  font-size: 12px;
  color: var(--m-text-3);
}
.tc-delivery-note {
  margin: 0;
  color: var(--m-text-3);
}
.tc-delivery-actions {
  display: flex;
  justify-content: flex-end;
}
.tc-empty {
  margin: 0;
  padding: 18px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  text-align: center;
}
</style>
