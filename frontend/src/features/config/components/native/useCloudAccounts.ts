// features/config/components/native/useCloudAccounts.ts —— 网盘账号卡片的读写（设计 6.6「115 网盘」）
// 只管这张卡片的网盘（115 面板是 pan115，秒传面板是夸克、UC、天翼）。每个账号自己的 revision；
// 设默认、停用、删除默认账号会让后端换默认账号（另一个账号的版本也变），所以做完重读列表。
// 删除先查用途：有人用就列出来再确认强制删；删的时候刚好有人用上（ACCOUNT_IN_USE）也一样。
// 115 账号还有回收站密码（清空回收站的维护任务用），版本号是密码自己的（没设过是 0）。
// 409 版本冲突重读列表，这一行写明请再操作一次；没收到结果时这一行可以用同一个请求再试。
import { computed, reactive, ref, shallowRef } from 'vue'
import { ApiError } from '@/api/errors'
import { bindingLabel, useMediaDirectoriesApi } from '@/api/media/directories'
import { errorLine } from '@/api/media/errors'
import { useMediaIntegrationsApi } from '@/api/media/integrations'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { usePrompt } from '@/composables/usePrompt'
import { useToast } from '@/composables/useToast'
import type { DirTarget } from '@/features/media/components/CloudDirPicker.vue'
import type {
  CloudAccountUsageItem,
  CloudAccountView,
  CloudProvider,
  RecyclePasswordView,
} from '@/types/media'
import { credentialHint, usageText } from './cloudAccountsView'

type Action = 'verify' | 'default' | 'toggle' | 'rename' | 'dir' | 'delete' | 'recycle'

interface RowState {
  busy: Action | null
  error: string | null
  pending: { action: Action; intent: WriteIntent<unknown> } | null
}

const IDLE: RowState = Object.freeze({ busy: null, error: null, pending: null })
const isCode = (err: unknown, code: string) => err instanceof ApiError && err.code === code

function usageOf(err: unknown): CloudAccountUsageItem[] {
  const details = err instanceof ApiError ? err.details : null
  const items =
    details && typeof details === 'object' ? (details as { items?: unknown }).items : null
  return Array.isArray(items) ? (items as CloudAccountUsageItem[]) : []
}

export function useCloudAccounts(providers: readonly CloudProvider[]) {
  const dirs = useMediaDirectoriesApi()
  const api = useMediaIntegrationsApi()
  const toast = useToast()
  const { confirm } = useConfirm()
  const { prompt } = usePrompt()

  const accounts = shallowRef<CloudAccountView[]>([])
  const loading = ref(false)
  const loadError = shallowRef<unknown>(null)
  const rows = reactive<Record<string, RowState>>({})
  const passwords = reactive<Record<string, RecyclePasswordView>>({})
  const adding = reactive({
    name: '',
    provider: providers[0],
    busy: false,
    error: null as string | null,
    pending: null as WriteIntent<CloudAccountView> | null,
  })

  const label = (account: CloudAccountView) => bindingLabel(account.binding_id, accounts.value)
  const rowOf = (id: string): RowState => rows[id] ?? IDLE
  const setRow = (id: string, patch: Partial<RowState>) => {
    rows[id] = { ...rowOf(id), ...patch }
  }
  const canAdd = computed(() => adding.name.trim().length > 0 && !adding.busy)

  async function loadPasswords(list: CloudAccountView[]): Promise<void> {
    await Promise.all(
      list
        .filter((a) => a.provider_id === 'pan115')
        .map(async (a) => {
          try {
            passwords[a.binding_id] = await api.recyclePassword(a.binding_id)
          } catch {
            // 回收站密码只是一个附加设置：读不到时这一行不显示状态
          }
        }),
    )
  }

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    try {
      const all = await dirs.cloudAccounts()
      const mine = all.filter((a) => providers.includes(a.provider_id))
      accounts.value = mine
      await loadPasswords(mine)
    } catch (err) {
      loadError.value = err
    } finally {
      loading.value = false
    }
  }

  function replace(next: CloudAccountView): void {
    accounts.value = accounts.value.map((a) => (a.binding_id === next.binding_id ? next : a))
  }

  async function run(
    account: CloudAccountView,
    action: Action,
    intent: WriteIntent<unknown>,
  ): Promise<void> {
    const id = account.binding_id
    setRow(id, { busy: action, error: null })
    try {
      const result = await api.send(intent)
      setRow(id, { busy: null, pending: null })
      await succeeded(account, action, result)
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        setRow(id, { busy: null, pending: { action, intent } })
        return
      }
      setRow(id, { busy: null, pending: null })
      await failed(account, action, err)
    }
  }

  async function succeeded(account: CloudAccountView, action: Action, result: unknown) {
    if (action === 'recycle') {
      const view = result as RecyclePasswordView
      passwords[view.binding_id] = view
      toast.success(
        view.configured ? `已设置「${label(account)}」的回收站密码` : '已清掉回收站密码',
      )
      return
    }
    const next = result as CloudAccountView
    if (action === 'delete') {
      // 名字要在拿掉这一行之前取：拿掉以后列表里就找不到这个账号了
      const name = label(account)
      accounts.value = accounts.value.filter((a) => a.binding_id !== account.binding_id)
      toast.success(`已删除「${name}」`)
      if (account.is_default) await load()
      return
    }
    replace(next)
    if (action === 'verify') toast.success(`核对过了：「${label(next)}」还是同一个账号`)
    else if (action === 'dir') toast.success(`「${label(next)}」的默认目录已保存`)
    else if (action === 'rename') toast.success(`已改名为「${next.name}」`)
    if (action === 'default' || action === 'toggle') await load()
  }

  async function failed(account: CloudAccountView, action: Action, err: unknown) {
    const id = account.binding_id
    if (isCode(err, 'REVISION_CONFLICT')) {
      await load()
      setRow(id, { error: '这个账号刚被别处改过，已经重新读取，请再操作一次。' })
      return
    }
    if (isCode(err, 'ACCOUNT_IDENTITY_CHANGED')) {
      setRow(id, {
        error: `${credentialHint(account.provider_id)}现在登录的是另一个账号。要用那个账号就添加一个新的，这个账号保留着。`,
      })
      return
    }
    if (isCode(err, 'CREDENTIAL_UNAVAILABLE')) {
      setRow(id, { error: `读不到${credentialHint(account.provider_id)}：先配好再试。` })
      return
    }
    if (action === 'delete' && isCode(err, 'ACCOUNT_IN_USE')) {
      if (await confirmDelete(account, usageOf(err))) {
        await run(account, 'delete', dirs.deleteAccountIntent(account, label(account), true))
      }
      return
    }
    setRow(id, { error: errorLine(err) })
  }

  async function add(): Promise<void> {
    if (!canAdd.value) return
    await sendAdd(dirs.createAccountIntent(adding.provider, adding.name.trim()))
  }

  async function sendAdd(intent: WriteIntent<CloudAccountView>): Promise<void> {
    adding.busy = true
    adding.error = null
    const provider = (intent.body as { provider_id: CloudProvider }).provider_id
    try {
      const created = await dirs.send(intent)
      adding.pending = null
      adding.name = ''
      accounts.value = [
        ...accounts.value.filter((a) => a.binding_id !== created.binding_id),
        created,
      ]
      await loadPasswords([created])
      toast.success(`已添加「${label(created)}」`)
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        adding.pending = intent
        return
      }
      adding.pending = null
      if (isCode(err, 'ACCOUNT_ALREADY_EXISTS')) {
        adding.error = '这个账号已经添加过：同一个网盘账号只能加一次，直接改原来那个。'
      } else if (isCode(err, 'CREDENTIAL_UNAVAILABLE')) {
        adding.error = `读不到${credentialHint(provider)}：先配好再添加。`
      } else {
        adding.error = errorLine(err)
      }
    } finally {
      adding.busy = false
    }
  }

  async function resendAdd(): Promise<void> {
    if (adding.pending) await sendAdd(adding.pending)
  }

  function dismissAdd(): void {
    if (adding.pending) forgetPending(adding.pending.key)
    adding.pending = null
    void load()
  }

  const verify = (a: CloudAccountView) => run(a, 'verify', dirs.verifyAccountIntent(a, label(a)))
  const makeDefault = (a: CloudAccountView) =>
    run(a, 'default', dirs.defaultAccountIntent(a, label(a)))

  async function toggle(a: CloudAccountView): Promise<void> {
    if (a.enabled) {
      const ok = await confirm({
        title: `停用「${label(a)}」？`,
        message:
          '停用以后不能再作为订阅、STRM 的存放账号；它是默认账号时，默认会换成另一个已核对的账号。重新启用时会先核对身份。',
        okText: '停用',
        danger: true,
      })
      if (!ok) return
    }
    const verb = a.enabled ? '停用' : '启用'
    await run(
      a,
      'toggle',
      dirs.accountIntent(
        a.binding_id,
        a.revision,
        { enabled: !a.enabled },
        `${verb}网盘账号：${label(a)}`,
      ),
    )
  }

  async function rename(a: CloudAccountView): Promise<void> {
    const input = await prompt({ title: '改账号名', defaultValue: a.name, okText: '改名' })
    const name = input?.trim() ?? ''
    if (!name || name === a.name) return
    await run(
      a,
      'rename',
      dirs.accountIntent(a.binding_id, a.revision, { name }, `改网盘账号名：${label(a)}`),
    )
  }

  async function pickDir(a: CloudAccountView, target: DirTarget): Promise<void> {
    if (target.root_id === a.default_root_id) return
    await run(
      a,
      'dir',
      dirs.accountIntent(
        a.binding_id,
        a.revision,
        { default_root_id: target.root_id },
        `改「${label(a)}」的默认目录`,
      ),
    )
  }

  function confirmDelete(a: CloudAccountView, usage: CloudAccountUsageItem[]): Promise<boolean> {
    const used = usage.length > 0
    return confirm({
      title: `删除「${label(a)}」？`,
      message: used
        ? `还有 ${usage.length} 处在用：${usageText(usage)}。删了以后它们会找不到这个账号，要改到别的账号才能继续跑。`
        : '删除以后订阅、STRM 不能再选这个账号；云盘里的文件不动。',
      okText: used ? '仍然删除' : '删除',
      danger: true,
    })
  }

  async function remove(a: CloudAccountView): Promise<void> {
    setRow(a.binding_id, { error: null })
    let usage: CloudAccountUsageItem[]
    try {
      usage = (await dirs.accountUsage(a.binding_id)).items
    } catch (err) {
      setRow(a.binding_id, { error: `查不到这个账号还被谁用着：${errorLine(err)}` })
      return
    }
    if (!(await confirmDelete(a, usage))) return
    await run(a, 'delete', dirs.deleteAccountIntent(a, label(a), usage.length > 0))
  }

  async function setRecycle(a: CloudAccountView): Promise<void> {
    const input = await prompt({
      title: '设置回收站密码',
      message: '115 设置了回收站密码时，清空回收站（自动化里的维护任务）要用它。',
      password: true,
      okText: '保存',
    })
    if (!input) return
    const revision = passwords[a.binding_id]?.revision ?? 0
    await run(a, 'recycle', api.recyclePasswordIntent(a.binding_id, revision, input, label(a)))
  }

  async function clearRecycle(a: CloudAccountView): Promise<void> {
    const ok = await confirm({
      title: '清掉回收站密码？',
      message: '清掉以后，115 设置了回收站密码时清空回收站会失败。',
      okText: '清掉',
    })
    if (!ok) return
    const revision = passwords[a.binding_id]?.revision ?? 0
    await run(a, 'recycle', api.recyclePasswordIntent(a.binding_id, revision, null, label(a)))
  }

  async function resend(a: CloudAccountView): Promise<void> {
    const job = rowOf(a.binding_id).pending
    if (job) await run(a, job.action, job.intent)
  }

  async function dismiss(a: CloudAccountView): Promise<void> {
    const job = rowOf(a.binding_id).pending
    if (job) forgetPending(job.intent.key)
    setRow(a.binding_id, { pending: null })
    await load()
  }

  return {
    accounts,
    loading,
    loadError,
    passwords,
    adding,
    canAdd,
    label,
    rowOf,
    load,
    add,
    resendAdd,
    dismissAdd,
    verify,
    makeDefault,
    toggle,
    rename,
    pickDir,
    remove,
    setRecycle,
    clearRecycle,
    resend,
    dismiss,
  }
}
