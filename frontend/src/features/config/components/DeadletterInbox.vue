<script setup lang="ts">
// features/config/components/DeadletterInbox.vue —— 没发出去的通知（死信）
// 后端 admin/routes_deadletter.py。送达不明的（maybe_delivered）可能已经到了：补发前先确认，免得发出两条。
// 补发：单条放回通知队列（又失败会生成新的一条）；合并通知直接发。标记已处理：不补发，只是不再列出。

import { onMounted, ref } from 'vue'
import { ApiError, NetworkError, TimeoutError } from '@/api/errors'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import type { DeadletterItem } from '../api'
import { useConfigStore } from '../store'

const store = useConfigStore()
const toast = useToast()
const { confirm } = useConfirm()

const HANDLED_TEXT: Record<string, string> = {
  resent: '已补发',
  requeued: '已重新排队',
  dismissed: '已标记处理',
  partially_resent: '已补发一部分，剩下的另记一条',
}

const items = ref<DeadletterItem[]>([])
const pending = ref(0)
const truncated = ref(false)
const loaded = ref(false)
const loadError = ref('')
const showHandled = ref(false)
const busy = ref<Set<string>>(new Set())

// 别处已经处理、正在补发、记录已被清理：不算失败，提示一下并刷新列表
const STALE_CODES = new Set([
  'DEADLETTER_ALREADY_HANDLED',
  'DEADLETTER_REPLAY_BUSY',
  'DEADLETTER_NOT_FOUND',
])

function errorText(err: unknown): string {
  return (err instanceof Error && err.message) || '网络或服务异常'
}

function errorCode(err: unknown): string {
  return err instanceof ApiError ? (err.code ?? '') : ''
}

async function load(): Promise<void> {
  try {
    const data = await store.api.deadletters.list({ includeHandled: showHandled.value })
    items.value = data?.items ?? []
    pending.value = Number(data?.pending ?? 0)
    truncated.value = !!data?.truncated
    store.deadletterPending = pending.value
    loadError.value = ''
  } catch (err) {
    loadError.value = errorText(err)
  } finally {
    loaded.value = true
  }
}

function when(ts: number): string {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function label(item: DeadletterItem): string {
  return item.title || '这条通知'
}

async function replay(item: DeadletterItem): Promise<void> {
  if (busy.value.has(item.id)) return
  if (item.maybe_delivered) {
    const go = await confirm({
      title: '补发这条通知？',
      message:
        '这条可能已经送到了（送达不明，或上次补发结果不明）。先去 TG 群里看看，确认没收到再补发，免得发出两条。',
      okText: '确认没收到，补发',
      danger: true,
    })
    if (!go) return
  }
  busy.value.add(item.id)
  try {
    const r = await store.api.deadletters.replay(item.id)
    if (r?.action === 'resent') toast.success(`已补发：${label(item)}`)
    else toast.success(`已重新排队补发：${label(item)}；又失败会生成新的一条`)
    await load()
  } catch (err) {
    await replayFailed(err)
  } finally {
    busy.value.delete(item.id)
  }
}

// 不管哪种都刷新列表：结果不明的会带上「先去 TG 核对」，再点补发会先确认；别处处理过的会消失
async function replayFailed(err: unknown): Promise<void> {
  const code = errorCode(err)
  if (code === 'DEADLETTER_RESEND_UNKNOWN' || code === 'DEADLETTER_PARTIALLY_RESENT') {
    toast.warn(errorText(err), { duration: 8000 })
  } else if (err instanceof TimeoutError || err instanceof NetworkError) {
    // 没等到后端的结果，后端可能还在发
    toast.warn('没等到补发结果，可能已经发出去了；先去 TG 核对，再看这里的最新状态', {
      duration: 8000,
    })
  } else if (STALE_CODES.has(code)) {
    toast.info(errorText(err))
  } else if (code === 'DEADLETTER_REPLAY_FAILED') {
    // 后端的原因已经写了「没法补发」或「补发失败」，原样显示
    toast.error(errorText(err))
  } else {
    toast.error(`补发失败：${errorText(err)}`)
  }
  await load()
}

async function dismiss(item: DeadletterItem): Promise<void> {
  if (busy.value.has(item.id)) return
  busy.value.add(item.id)
  try {
    await store.api.deadletters.dismiss(item.id)
    toast.info(`已标记处理：${label(item)}`)
    await load()
  } catch (err) {
    if (STALE_CODES.has(errorCode(err))) {
      toast.info(errorText(err))
      await load()
    } else {
      toast.error(`标记失败：${errorText(err)}`)
    }
  } finally {
    busy.value.delete(item.id)
  }
}

async function toggleHandled(): Promise<void> {
  showHandled.value = !showHandled.value
  await load()
}

onMounted(() => {
  void load()
})
</script>

<template>
  <section class="cfg-card dl-inbox" data-card="deadletters" :data-pending="pending > 0">
    <header class="dl-head">
      <span class="dl-icon" aria-hidden="true">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M22 12h-6l-2 3h-4l-2-3H2" />
          <path
            d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"
          />
        </svg>
      </span>
      <div class="dl-title">
        <h3>没发出去的通知</h3>
        <p>重试用完、或说不准发没发出去的，都在这里；确认后补发，或标记已处理。</p>
      </div>
      <span class="dl-count" data-role="deadletter-count" :data-zero="pending === 0">
        <b>{{ pending }}</b> 条待处理
      </span>
    </header>

    <p v-if="loadError" class="dl-error" role="alert">读取失败：{{ loadError }}</p>
    <p v-else-if="loaded && !items.length" class="dl-empty">
      {{ showHandled ? '保留期内没有死信记录。' : '没有要处理的通知。' }}
    </p>
    <ul v-else-if="items.length" class="dl-list">
      <li
        v-for="item in items"
        :key="item.id"
        class="dl-row"
        :data-deadletter="item.id"
        :data-maybe-delivered="item.maybe_delivered"
        :data-handled="!!item.handled"
      >
        <div class="dl-main">
          <div class="dl-line">
            <strong>{{ label(item) }}</strong>
            <time>{{ when(item.ts) }}</time>
          </div>
          <p class="dl-reason" :data-tone="item.maybe_delivered ? 'warn' : 'err'">
            {{ item.reason_text }}
          </p>
          <p v-if="item.partial_sent" class="dl-partial" data-role="partial-sent">
            前面的部分已经发出去了，补发只发剩下的
          </p>
          <p v-if="item.error" class="dl-detail">
            {{ item.error }}<template v-if="item.attempts"> · 试了 {{ item.attempts }} 次</template>
          </p>
        </div>
        <div class="dl-actions">
          <span v-if="item.handled" class="dl-handled">
            {{ HANDLED_TEXT[item.handled.action] ?? '已处理'
            }}<template v-if="item.handled.user"> · {{ item.handled.user }}</template>
          </span>
          <template v-else>
            <button
              v-if="item.replay !== 'none'"
              class="btn btn-sm btn-primary"
              type="button"
              data-action="replay-deadletter"
              :disabled="busy.has(item.id)"
              @click="replay(item)"
            >
              补发
            </button>
            <button
              class="btn btn-sm btn-ghost"
              type="button"
              data-action="dismiss-deadletter"
              :disabled="busy.has(item.id)"
              @click="dismiss(item)"
            >
              标记已处理
            </button>
          </template>
        </div>
      </li>
    </ul>

    <footer class="dl-foot">
      <span v-if="truncated">只列出最新的 200 条。</span>
      <button
        class="dl-toggle"
        type="button"
        data-action="toggle-handled-deadletters"
        @click="toggleHandled"
      >
        {{ showHandled ? '只看待处理' : '显示已处理' }}
      </button>
    </footer>
  </section>
</template>

<style scoped>
.dl-inbox {
  --tone: var(--state-idle);
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 20px;
}
.dl-inbox[data-pending='true'] {
  --tone: var(--state-warning);
  border-color: color-mix(in srgb, var(--state-warning) 35%, var(--border));
}
.dl-head {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
}
.dl-icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  color: var(--tone);
  background: color-mix(in srgb, var(--tone) 13%, transparent);
}
.dl-icon svg {
  width: 17px;
  height: 17px;
}
.dl-title h3 {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.dl-title p {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.dl-count {
  padding: 4px 12px;
  border-radius: 999px;
  font-size: var(--fs-sm);
  white-space: nowrap;
  color: color-mix(in srgb, var(--state-warning) 75%, var(--text-strong));
  background: color-mix(in srgb, var(--state-warning) 14%, transparent);
}
.dl-count[data-zero='true'] {
  color: var(--text-faint);
  background: color-mix(in srgb, var(--text) 6%, transparent);
}
.dl-count b {
  font-weight: 700;
}
.dl-empty,
.dl-error {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.dl-error {
  color: var(--state-error);
}
.dl-list {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
  border: 1px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
}
.dl-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 16px;
  padding: 12px 14px;
  background: var(--surface-1);
}
.dl-row + .dl-row {
  border-top: 1px solid var(--border);
}
.dl-row[data-handled='true'] {
  opacity: 0.66;
}
.dl-line {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}
.dl-line strong {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-strong);
}
.dl-line time {
  flex: 0 0 auto;
  font-size: var(--fs-xs);
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.dl-reason {
  margin-top: 2px;
  font-size: var(--fs-sm);
  color: color-mix(in srgb, var(--state-error) 70%, var(--text-strong));
}
.dl-reason[data-tone='warn'] {
  color: color-mix(in srgb, var(--state-warning) 75%, var(--text-strong));
}
.dl-partial {
  margin-top: 2px;
  font-size: var(--fs-xs);
  color: color-mix(in srgb, var(--state-warning) 60%, var(--text-muted));
}
.dl-detail {
  margin-top: 2px;
  font-size: var(--fs-xs);
  color: var(--text-faint);
  overflow-wrap: anywhere;
}
.dl-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.dl-handled {
  font-size: var(--fs-xs);
  color: var(--text-faint);
  white-space: nowrap;
}
.dl-foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.dl-toggle {
  border: 0;
  background: transparent;
  color: var(--accent-text, var(--accent));
  font: inherit;
  cursor: pointer;
}
.dl-toggle:hover {
  text-decoration: underline;
}
.dl-toggle:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
@media (max-width: 720px) {
  .dl-row {
    grid-template-columns: 1fr;
  }
}
</style>
