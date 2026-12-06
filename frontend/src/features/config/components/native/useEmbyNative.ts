// features/config/components/native/useEmbyNative.ts —— Emby 原生卡片的读写
// GET /emby/server 读设置，/health 的 emby_sync 是条目同步的状态（读不到不影响设置）。
// 保存只交改过的字段，版本号用读到的 revision（没保存过是 0）；打开「同步删除云盘文件」先确认。
// 409 版本冲突：重读，草稿做三方合并（自己没改的换成新的），两边都改了的写出来，再点保存按新版本交。
// 没收到结果时卡片顶部可以用同一个请求再试（保存、核对、同步都一样）。
import { computed, ref, shallowRef } from 'vue'
import { ApiError } from '@/api/errors'
import { errorLine } from '@/api/media/errors'
import { useMediaIntegrationsApi } from '@/api/media/integrations'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useMediaSystemApi } from '@/api/media/system'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import { rebase } from '@/features/media/rebase'
import type { EmbyItemSyncView, EmbyServerView } from '@/types/media'
import {
  embyChanges,
  embyDraftOf,
  embyStatus,
  validateEmby,
  type EmbyDraft,
  type EmbyErrors,
} from './embyNative'

type Action = 'save' | 'verify' | 'sync'

const LABELS: Record<keyof EmbyDraft, string> = {
  name: '服务器名',
  enabled: '由原生后端处理推送',
  notifications: '发 Emby 通知',
  events: '发通知的事件',
  merge: '合并入库通知',
  seconds: '合并等待',
  delete_strm: '同步删除 STRM',
  delete_cloud: '同步删除云盘文件',
}

const isCode = (err: unknown, code: string) => err instanceof ApiError && err.code === code

export function useEmbyNative() {
  const api = useMediaIntegrationsApi()
  const system = useMediaSystemApi()
  const toast = useToast()
  const { confirm } = useConfirm()

  const view = shallowRef<EmbyServerView | null>(null)
  const draft = ref<EmbyDraft | null>(null)
  const sync = shallowRef<unknown>(null)
  const loading = ref(false)
  const loadError = shallowRef<unknown>(null)
  const busy = ref<Action | null>(null)
  const submitted = ref(false)
  const message = ref<string | null>(null)
  const pending = shallowRef<{ action: Action; intent: WriteIntent<unknown> } | null>(null)

  const status = computed(() => (view.value ? embyStatus(view.value) : null))
  const errors = computed<EmbyErrors>(() => (draft.value ? validateEmby(draft.value) : {}))
  const shownErrors = computed<EmbyErrors>(() => (submitted.value ? errors.value : {}))
  const changes = computed(() =>
    view.value && draft.value ? embyChanges(view.value, draft.value) : {},
  )
  const changed = computed(() => Object.keys(changes.value).length > 0)
  const saved = computed(() => !!view.value?.server_id)
  const canSave = computed(() => !!view.value?.configured && changed.value && busy.value === null)
  const canVerify = computed(() => saved.value && !!view.value?.configured && busy.value === null)
  const canSync = computed(() => canVerify.value && !!view.value?.enabled)

  async function refreshSync(): Promise<void> {
    try {
      sync.value = (await system.health()).emby_sync ?? null
    } catch {
      // 同步状态只是参考，读不到时保留上一次的
    }
  }

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    try {
      const [server] = await Promise.all([api.embyServer(), refreshSync()])
      view.value = server
      draft.value = embyDraftOf(server)
      submitted.value = false
      message.value = null
    } catch (err) {
      loadError.value = err
    } finally {
      loading.value = false
    }
  }

  /** 后端给了新的设置：没改的格子换成新的，自己改了的留着；返回两边都改了的项 */
  function absorb(next: EmbyServerView): string[] {
    const old = view.value
    view.value = next
    if (!old || !draft.value) {
      draft.value = embyDraftOf(next)
      return []
    }
    const merged = rebase(embyDraftOf(old), embyDraftOf(next), draft.value)
    draft.value = merged.draft
    return merged.clashes.map((key) => LABELS[key] ?? String(key))
  }

  async function run(action: Action, intent: WriteIntent<unknown>): Promise<void> {
    busy.value = action
    message.value = null
    try {
      const result = await api.send(intent)
      pending.value = null
      await succeeded(action, result)
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = { action, intent }
        return
      }
      pending.value = null
      await failed(action, err)
    } finally {
      busy.value = null
    }
  }

  async function succeeded(action: Action, result: unknown): Promise<void> {
    if (action === 'sync') {
      const done = result as EmbyItemSyncView
      toast.success(`读了 ${done.scanned} 个条目，对上 ${done.observed} 个本项目生成的 STRM`)
      await refreshSync()
      return
    }
    const next = result as EmbyServerView
    if (action === 'verify') {
      absorb(next)
      toast.success('核对过了：还是绑定的那台 Emby')
      return
    }
    const before = view.value?.server_id
    view.value = next
    draft.value = embyDraftOf(next)
    submitted.value = false
    toast.success(
      before && next.server_id && before !== next.server_id
        ? '已保存，改绑到了现在连的这台 Emby'
        : '已保存 Emby 原生设置',
    )
    void refreshSync()
  }

  async function failed(action: Action, err: unknown): Promise<void> {
    if (isCode(err, 'REVISION_CONFLICT')) {
      try {
        const clashes = absorb(await api.embyServer())
        message.value =
          '设置刚被别处改过，已经重新读取。你的改动还在，再点一次保存会按最新版本提交' +
          (clashes.length > 0 ? `；这几项两边都改了，会用你的：${clashes.join('、')}` : '')
      } catch (reloadErr) {
        message.value = `设置刚被别处改过，重新读取也失败了：${errorLine(reloadErr)}`
      }
      return
    }
    if (action === 'verify' && isCode(err, 'ACCOUNT_IDENTITY_CHANGED')) {
      message.value =
        '集成设置里的地址或 API Key 现在连到另一台 Emby。保存一次会改绑到这台，旧服务器的条目对应关系会清掉。'
      return
    }
    if (action === 'sync' && isCode(err, 'INVALID_STATE')) {
      message.value = '停用中不能同步：先打开「由原生后端处理 Emby 推送」并保存'
      return
    }
    message.value = errorLine(err)
  }

  async function save(): Promise<void> {
    submitted.value = true
    const current = view.value
    if (!current || !canSave.value || Object.keys(errors.value).length > 0) return
    const patch = changes.value
    if (patch.delete_cloud === true) {
      const ok = await confirm({
        title: '同步删除云盘文件？',
        message:
          '打开以后，在 Emby 里删除媒体时，会把本项目生成的 STRM 对应的云盘源文件也删掉，删了就找不回来。只处理对得上本项目 STRM 的条目。',
        okText: '打开并保存',
        danger: true,
      })
      if (!ok) return
    }
    await run('save', api.embySaveIntent(current.revision, patch))
  }

  async function verify(): Promise<void> {
    if (view.value && canVerify.value)
      await run('verify', api.embyVerifyIntent(view.value.revision))
  }

  async function syncNow(): Promise<void> {
    if (view.value && canSync.value) await run('sync', api.embySyncIntent(view.value.revision))
  }

  async function resend(): Promise<void> {
    const job = pending.value
    if (job) await run(job.action, job.intent)
  }

  async function dismiss(): Promise<void> {
    const job = pending.value
    if (job) forgetPending(job.intent.key)
    pending.value = null
    await load()
  }

  function discard(): void {
    if (view.value) draft.value = embyDraftOf(view.value)
    submitted.value = false
    message.value = null
  }

  return {
    view,
    draft,
    sync,
    loading,
    loadError,
    busy,
    message,
    pending,
    status,
    errors: shownErrors,
    changed,
    saved,
    canSave,
    canVerify,
    canSync,
    load,
    save,
    verify,
    syncNow,
    resend,
    dismiss,
    discard,
  }
}
