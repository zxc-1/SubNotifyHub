<script setup lang="ts">
// features/subscriptions/settings/components/AccountDefaultDirs.vue —— 每个网盘账号的默认目录（设计 6.2「默认目标」）
// 新建订阅、STRM、整理里换到某个账号时，目录先停在这个账号的默认目录（default_root_id）。
// 一账号一行，选了目录就保存（PATCH /cloud-accounts/{id}，带账号自己的 revision；后端核对是不是这个账号里的目录），
// 不走页面底部的保存条。409 是账号被别处改过：要页面重读账号列表，请用户再选一次；
// 没收到结果时这一行可以用同一个请求再试。停用的账号不能改。
import { reactive } from 'vue'
import { ApiError } from '@/api/errors'
import { bindingLabel, useMediaDirectoriesApi } from '@/api/media/directories'
import { describeMediaError } from '@/api/media/errors'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useToast } from '@/composables/useToast'
import CloudDirPicker, { type DirTarget } from '@/features/media/components/CloudDirPicker.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import type { CloudAccountView } from '@/types/media'

const props = withDefaults(defineProps<{ accounts: CloudAccountView[]; disabled?: boolean }>(), {
  disabled: false,
})
const emit = defineEmits<{ updated: [account: CloudAccountView]; reload: [] }>()
const dirs = useMediaDirectoriesApi()
const toast = useToast()

interface RowState {
  busy: boolean
  error: string | null
  intent: WriteIntent<CloudAccountView> | null
}
const IDLE: RowState = Object.freeze({ busy: false, error: null, intent: null })
const rows = reactive<Record<string, RowState>>({})
const stateOf = (id: string): RowState => rows[id] ?? IDLE

function setRow(id: string, patch: Partial<RowState>): void {
  rows[id] = { ...stateOf(id), ...patch }
}

const label = (account: CloudAccountView) => bindingLabel(account.binding_id, props.accounts)
const valueOf = (account: CloudAccountView): DirTarget => ({
  binding_id: account.binding_id,
  root_id: account.default_root_id,
})

function errorText(err: unknown): string {
  const view = describeMediaError(err)
  return view.message && view.message !== view.title ? `${view.title}：${view.message}` : view.title
}

async function pick(account: CloudAccountView, target: DirTarget): Promise<void> {
  if (target.root_id === account.default_root_id) return
  const intent = dirs.accountIntent(
    account.binding_id,
    account.revision,
    { default_root_id: target.root_id },
    `改「${label(account)}」的默认目录`,
  )
  await send(account, intent)
}

async function send(
  account: CloudAccountView,
  intent: WriteIntent<CloudAccountView>,
): Promise<void> {
  const id = account.binding_id
  setRow(id, { busy: true, error: null, intent })
  try {
    const view = await dirs.send(intent)
    setRow(id, { busy: false, intent: null })
    emit('updated', view)
    toast.success(`「${label(account)}」的默认目录已保存`)
  } catch (err) {
    if (err instanceof WriteOutcomeUnknownError) {
      setRow(id, { busy: false })
      return
    }
    const stale = err instanceof ApiError && err.code === 'REVISION_CONFLICT'
    setRow(id, {
      busy: false,
      intent: null,
      error: stale ? '这个账号刚被别处改过，已经重新读取，请再选一次。' : errorText(err),
    })
    if (stale) emit('reload')
  }
}

function resend(account: CloudAccountView): void {
  const intent = stateOf(account.binding_id).intent
  if (intent) void send(account, intent)
}

function dismiss(account: CloudAccountView): void {
  const intent = stateOf(account.binding_id).intent
  if (intent) forgetPending(intent.key)
  setRow(account.binding_id, { intent: null })
}
</script>

<template>
  <p v-if="accounts.length === 0" class="ss-note" data-test="no-accounts">
    还没有网盘账号：先在「配置」里加账号。
  </p>
  <ul v-else class="add">
    <li v-for="a in accounts" :key="a.binding_id" class="add-row" :data-account-dir="a.binding_id">
      <div class="add-head">
        <span class="add-name">{{ label(a) }}</span>
        <span v-if="!a.enabled" class="add-tag">已停用</span>
        <span v-else-if="a.state !== 'verified'" class="add-tag">未核验</span>
        <span v-if="stateOf(a.binding_id).busy" class="add-busy" role="status">保存中…</span>
      </div>
      <CloudDirPicker
        v-if="a.enabled"
        :accounts="[a]"
        :model-value="valueOf(a)"
        hide-account
        :disabled="disabled || stateOf(a.binding_id).busy"
        @update:model-value="pick(a, $event)"
      />
      <p v-else class="ss-note">停用的账号不能改默认目录。</p>
      <p v-if="stateOf(a.binding_id).error" class="add-error" role="alert">
        {{ stateOf(a.binding_id).error }}
      </p>
      <UnknownOutcome
        v-if="stateOf(a.binding_id).intent?.state === 'unknown'"
        :description="stateOf(a.binding_id).intent!.description"
        can-resend
        :busy="stateOf(a.binding_id).busy"
        @resend="resend(a)"
        @dismiss="dismiss(a)"
      />
    </li>
  </ul>
</template>

<style scoped>
.add {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.add-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
.add-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}
.add-name {
  min-width: 0;
  font-size: var(--fs-sm);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.add-tag {
  padding: 1px 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 12%, transparent);
}
.add-busy {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.add-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
</style>
