<script setup lang="ts">
// features/subscriptions/components/ManualSources.vue —— 订阅详情的「自选来源」（设计 6.2）
// 自己贴的分享链接或磁力：增、删、改链接、停用 / 启用、重新核验。后端只回脱敏后的 masked_ref，
// 原链接和提取码不会再显示；同一个分享或同一个磁力（按 infohash）只记一条，重复添加回原来那条。
// 只改「启用」也会让后端把核验状态重置成「还没核验」。每次改动都会让订阅的版本号 +1。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { providerLabel } from '@/api/media/directories'
import { describeMediaError } from '@/api/media/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { toastReceipt } from '@/features/media/receipt'
import { ago, until } from '@/features/tasks/taskView'
import type { ManualSourceView, SubscriptionView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { useSubscriptionsApi } from '../api'
import { useSubscriptionsStore } from '../store'
import { reasonText, sourceValidation } from '../subscriptionView'

const props = defineProps<{
  sub: SubscriptionView
  reloadKey: number
  readOnly: boolean
  now: number
}>()
const emit = defineEmits<{ openJob: [jobId: string] }>()

const api = useSubscriptionsApi()
const store = useSubscriptionsStore()
const toast = useToast()
const { confirm } = useConfirm()

const archived = computed(() => props.sub.lifecycle === 'archived')
const locked = computed(() => props.readOnly || archived.value)

// ---- 列表 ----
const items = ref<ManualSourceView[]>([])
const loaded = ref(false)
const loadError = ref<unknown>(null)
let controller: AbortController | null = null

async function load(): Promise<void> {
  controller?.abort('superseded')
  const mine = new AbortController()
  controller = mine
  loadError.value = null
  try {
    const page = await api.sources(props.sub.subscription_id, mine.signal)
    if (controller !== mine) return
    items.value = page.items
    loaded.value = true
  } catch (err) {
    if (controller === mine && !(err instanceof AbortError)) loadError.value = err
  } finally {
    if (controller === mine) controller = null
  }
}

watch(
  () => [props.sub.subscription_id, props.reloadKey] as const,
  () => void load(),
  { immediate: true },
)
onBeforeUnmount(() => controller?.abort('closed'))

// ---- 写操作 ----
type Action = 'source-add' | `source-${'patch' | 'delete' | 'revalidate'}:${string}`
const busy = ref<Action | null>(null)
/** 结果未知时「用同一个请求再试」要原样重发：按动作记下这次的调用 */
const resend = new Map<Action, () => Promise<void>>()

const SOURCE_ERRORS: Record<string, string> = {
  RAPID_DISABLED_BY_POLICY:
    '这个网盘的分享要跨网盘秒传，订阅没开秒传（在「编辑」的「秒传」里打开）',
  IDEMPOTENCY_CONFLICT: '和另一条自选链接重复',
  VALIDATION_ERROR: '链接不对：认不出是哪个网盘的分享或磁力',
  INVALID_STATE: '订阅已归档，不能再改自选链接',
  NOT_FOUND: '这条链接已经不在了',
}

function errorText(err: unknown): string {
  if (err instanceof ApiError && err.code) {
    const known = SOURCE_ERRORS[err.code]
    if (known) return known
    const reason = reasonText(err.code)
    if (reason && reason !== err.code) return reason
  }
  return describeMediaError(err).message
}

async function run(action: Action, label: string, call: () => Promise<void>): Promise<boolean> {
  if (busy.value) return false
  busy.value = action
  resend.set(action, () => run(action, label, call).then(() => undefined))
  try {
    await call()
    resend.delete(action)
    return true
  } catch (err) {
    if (err instanceof WriteOutcomeUnknownError) {
      toast.warn(`${label}：没收到结果，请核对后再试`)
      void load()
    } else if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
      toast.warn(`${label}：订阅刚被别处改过，已经刷新，请再点一次`)
      void load()
    } else if (!(err instanceof AbortError)) {
      toast.error(`${label}失败：${errorText(err)}`)
      if (err instanceof ApiError && err.code === 'NOT_FOUND') void load()
    }
    if (!(err instanceof WriteOutcomeUnknownError)) resend.delete(action)
    return false
  } finally {
    busy.value = null
  }
}

// 添加
const newUrl = ref('')
const newPassword = ref('')
const canAdd = computed(() => !locked.value && newUrl.value.trim() !== '' && busy.value === null)

async function add(): Promise<void> {
  if (!canAdd.value) return
  const input = { url: newUrl.value.trim(), password: newPassword.value.trim() || null }
  const known = new Set(items.value.map((s) => s.source_id))
  await run('source-add', '添加自选链接', async () => {
    const change = await store.addSource(props.sub, input)
    newUrl.value = ''
    newPassword.value = ''
    if (change.source && known.has(change.source.source_id)) {
      toast.info('这条链接已经在了：同一个分享或同一个磁力只记一条')
    } else {
      toast.success('已添加自选链接，还没核验')
    }
    await load()
  })
}

// 停用 / 启用
async function toggle(source: ManualSourceView): Promise<void> {
  const enabled = source.enabled === false
  const label = enabled ? '启用自选链接' : '停用自选链接'
  await run(`source-patch:${source.source_id}`, label, async () => {
    await store.patchSource(props.sub, source.source_id, { enabled })
    toast.success(enabled ? '已启用：要重新核验' : '已停用：运行和搜索都不用这条链接')
    await load()
  })
}

// 改链接
const editing = ref<string | null>(null)
const editUrl = ref('')
const editPassword = ref('')
function startEdit(source: ManualSourceView): void {
  editing.value = source.source_id
  editUrl.value = ''
  editPassword.value = ''
}
function cancelEdit(): void {
  editing.value = null
  editUrl.value = ''
  editPassword.value = ''
}
async function saveEdit(source: ManualSourceView): Promise<void> {
  const url = editUrl.value.trim()
  if (!url) return
  // 换了链接，旧的提取码多半不对：没填就清空
  const changes = { url, password: editPassword.value.trim() || null }
  await run(`source-patch:${source.source_id}`, '改链接', async () => {
    await store.patchSource(props.sub, source.source_id, changes)
    toast.success('已改链接，要重新核验')
    cancelEdit()
    await load()
  })
}

// 重新核验
async function revalidate(source: ManualSourceView): Promise<void> {
  await run(`source-revalidate:${source.source_id}`, '重新核验', async () => {
    const receipt = await store.revalidateSource(props.sub, source.source_id)
    toastReceipt(toast, '重新核验', 'run', receipt, (jobId) => emit('openJob', jobId))
  })
}

// 删除
async function remove(source: ManualSourceView): Promise<void> {
  const ok = await confirm({
    title: '删除这条自选链接？',
    message: `${source.masked_ref ?? source.source_id}：删除后运行和搜索都不再用它，要用得重新贴一次。`,
    okText: '删除',
    danger: true,
  })
  if (!ok) return
  await run(`source-delete:${source.source_id}`, '删除自选链接', async () => {
    await store.deleteSource(props.sub, source.source_id)
    toast.success('已删除自选链接')
    await load()
  })
}

// ---- 结果未知 ----
const pending = computed(() => {
  const id = props.sub.subscription_id
  const actions: Action[] = [
    'source-add',
    ...items.value.flatMap((s) =>
      (['patch', 'delete', 'revalidate'] as const).map(
        (verb) => `source-${verb}:${s.source_id}` as Action,
      ),
    ),
  ]
  for (const action of actions) {
    const intent = store.intentFor(action, id)
    if (intent?.state === 'unknown') return { action, intent }
  }
  return null
})

function resendPending(): void {
  const call = pending.value && resend.get(pending.value.action)
  if (call) void call()
}
function dismissPending(): void {
  if (!pending.value) return
  resend.delete(pending.value.action)
  store.dismissIntent(pending.value.action, props.sub.subscription_id)
  void load()
}

// ---- 展示 ----
function kindText(source: ManualSourceView): string {
  if (source.resource_kind === 'magnet') return '磁力'
  return source.provider_id ? `${providerLabel(source.provider_id)} 分享` : '分享'
}
function checkedText(source: ManualSourceView): string | null {
  const at = Date.parse(source.checked_at ?? '')
  return Number.isFinite(at) ? `核验于 ${ago(at, props.now)}` : null
}
// next_check_at 是这次核验结果的过期时间（有效 1 天、其他 5 分钟，search.py 的 _source_recheck）。
// 后端不会到点自己再核验，只有点「重新核验」才会，所以写过期，不写「下次核验」。
function expiresText(source: ManualSourceView): string | null {
  const at = Date.parse(source.next_check_at ?? '')
  if (!Number.isFinite(at)) return null
  return at <= props.now ? '结果已过期' : `结果 ${until(at, props.now)}过期`
}
const rowBusy = (source: ManualSourceView) =>
  busy.value !== null && busy.value.endsWith(`:${source.source_id}`)
</script>

<template>
  <div class="ms">
    <p class="ms-note" data-test="sources-note">
      自己贴的分享链接或磁力，运行时排在搜索结果前面；核验时算进「最多尝试」，不占「找到几个有效就停」的名额。链接和提取码只在添加时发给后端，之后只显示脱敏后的样子；同一个分享、同一个磁力只记一条。
    </p>

    <UnknownOutcome
      v-if="pending"
      :description="pending.intent.description"
      :can-resend="resend.has(pending.action)"
      :busy="busy !== null"
      @resend="resendPending"
      @dismiss="dismissPending"
    />

    <form v-if="!archived" class="ms-add" data-test="add-form" @submit.prevent="add">
      <input
        v-model="newUrl"
        class="m-input ms-url"
        data-test="source-url"
        type="text"
        inputmode="url"
        autocomplete="off"
        spellcheck="false"
        placeholder="分享链接或磁力链接"
        aria-label="分享链接或磁力链接"
        :disabled="locked"
      />
      <input
        v-model="newPassword"
        class="m-input ms-password"
        data-test="source-password"
        type="password"
        autocomplete="off"
        placeholder="提取码（没有就留空）"
        aria-label="提取码"
        :disabled="locked"
      />
      <button
        type="submit"
        class="m-btn m-btn-sm m-btn-primary"
        data-action="add-source"
        :disabled="!canAdd"
      >
        {{ busy === 'source-add' ? '正在添加…' : '添加' }}
      </button>
    </form>

    <p v-if="loadError" class="ms-error" role="alert">
      自选链接没读到：{{ describeMediaError(loadError).message }}
      <button type="button" class="m-btn m-btn-sm m-btn-ghost" @click="load()">重试</button>
    </p>
    <p v-else-if="loaded && items.length === 0" class="ms-empty" data-test="sources-empty">
      还没有自选链接。
    </p>

    <ul v-if="items.length > 0" class="ms-list">
      <li
        v-for="source in items"
        :key="source.source_id"
        class="ms-row"
        :class="{ 'is-off': source.enabled === false }"
        :data-source="source.source_id"
      >
        <div class="ms-main">
          <code class="ms-ref">{{ source.masked_ref ?? source.source_id }}</code>
          <span class="ms-kind" data-test="kind">{{ kindText(source) }}</span>
          <span v-if="source.enabled === false" class="ms-off">已停用</span>
        </div>
        <div class="ms-state">
          <span class="ms-badge" :class="`is-${sourceValidation(source).tone}`">{{
            sourceValidation(source).label
          }}</span>
          <span v-if="sourceValidation(source).reason" class="ms-reason">{{
            sourceValidation(source).reason
          }}</span>
          <span
            v-if="checkedText(source)"
            class="ms-time"
            :title="formatDateTime(source.checked_at)"
            >{{ checkedText(source) }}</span
          >
          <span
            v-if="expiresText(source)"
            class="ms-time"
            data-test="expires"
            :title="formatDateTime(source.next_check_at)"
            >{{ expiresText(source) }}</span
          >
        </div>
        <div v-if="!archived" class="ms-actions">
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-ghost"
            data-action="revalidate"
            :disabled="locked || rowBusy(source) || busy !== null"
            @click="revalidate(source)"
          >
            重新核验
          </button>
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-ghost"
            :data-action="source.enabled === false ? 'enable' : 'disable'"
            :disabled="locked || busy !== null"
            @click="toggle(source)"
          >
            {{ source.enabled === false ? '启用' : '停用' }}
          </button>
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-ghost"
            data-action="edit"
            :disabled="locked || busy !== null"
            @click="startEdit(source)"
          >
            改链接
          </button>
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-ghost ms-danger"
            data-action="delete"
            :disabled="locked || busy !== null"
            @click="remove(source)"
          >
            删除
          </button>
        </div>
        <form
          v-if="editing === source.source_id"
          class="ms-edit"
          data-test="edit-form"
          @submit.prevent="saveEdit(source)"
        >
          <input
            v-model="editUrl"
            class="m-input ms-url"
            data-test="edit-url"
            type="text"
            inputmode="url"
            autocomplete="off"
            spellcheck="false"
            placeholder="新的分享链接或磁力链接"
            aria-label="新的分享链接或磁力链接"
          />
          <input
            v-model="editPassword"
            class="m-input ms-password"
            data-test="edit-password"
            type="password"
            autocomplete="off"
            placeholder="新链接的提取码"
            aria-label="新链接的提取码"
          />
          <button
            type="submit"
            class="m-btn m-btn-sm m-btn-primary"
            data-action="save-edit"
            :disabled="editUrl.trim() === '' || busy !== null"
          >
            保存
          </button>
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-glass"
            data-action="cancel-edit"
            @click="cancelEdit"
          >
            取消
          </button>
        </form>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.ms {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ms-note,
.ms-empty {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ms-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.ms-add,
.ms-edit {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.ms-url {
  flex: 1 1 320px;
  min-width: 0;
}
.ms-password {
  flex: 0 1 200px;
  min-width: 0;
}
.ms-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.ms-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 6px 16px;
  align-items: center;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
}
.ms-row.is-off {
  opacity: 0.72;
}
.ms-main,
.ms-state {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  min-width: 0;
}
.ms-state {
  grid-column: 1;
}
.ms-actions {
  grid-column: 2;
  grid-row: 1 / span 2;
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
}
.ms-edit {
  grid-column: 1 / -1;
}
.ms-ref {
  font-size: var(--fs-sm);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.ms-kind,
.ms-time,
.ms-reason {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ms-reason {
  color: var(--m-text-2);
}
.ms-off {
  font-size: var(--fs-xs);
  color: var(--state-warning);
}
.ms-badge {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--m-text-2);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
}
.ms-badge.is-success {
  color: var(--state-success);
}
.ms-badge.is-warning {
  color: var(--state-warning);
}
.ms-badge.is-danger {
  color: var(--state-error);
}
.ms-danger:not(:disabled) {
  color: var(--state-error);
}
@media (max-width: 768px) {
  .ms-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .ms-actions {
    grid-column: 1;
    grid-row: auto;
    justify-content: flex-start;
  }
}
</style>
