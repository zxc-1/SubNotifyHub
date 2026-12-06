// features/config/components/native/useRe0OAuth.ts —— HDHive 官方接口授权卡片的读写（设计 6.6「HDHive」）
// 两件事各管各的版本号：
//   应用密钥：POST /search/credentials/re0（和 /revoke），版本号是全局配置的 revision，存完重读配置；
//   账号授权：/search/re0/authorize、/confirm、/disconnect，版本号是账号自己的 account_revision。
// 授权页地址（里面带 state）只在 /authorize 的回复里有，只放内存：刷新页面就接不上，要重新发起。
// 授权码、state、密钥都是敏感请求，没收到结果时只在本页记着可以重发，不写进 sessionStorage。
import { computed, ref, shallowRef } from 'vue'
import { ApiError } from '@/api/errors'
import { describeMediaError, errorLine } from '@/api/media/errors'
import { useMediaIntegrationsApi } from '@/api/media/integrations'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import type { Re0Account, Re0Authorization } from '@/types/media'
import { useNativeConfig } from './nativeConfig'
import { reasonText } from './nativeText'
import { parseCallback } from './re0OAuthView'

type AccountAction = 'authorize' | 'confirm' | 'disconnect'
type SecretAction = 'save' | 'revoke'

const codeOf = (err: unknown) => (err instanceof ApiError ? err.code : null)
const isSearchReason = (code: string | null | undefined): code is string =>
  !!code && (code.startsWith('SEARCH_') || code === 'CREDENTIAL_UNAVAILABLE')

const ACTION_LABEL: Record<AccountAction, string> = {
  authorize: '发起授权',
  confirm: '完成授权',
  disconnect: '断开',
}

/** 换令牌没成功时后端回的原因码，在「刚贴完授权码」这个语境下说得具体一点 */
function confirmFailure(reason: string | null): string {
  if (reason === 'RE0_EXCHANGE_OUTCOME_UNKNOWN') {
    return '用授权码换令牌没成功（授权码可能过期、用过了，或者连不上 HDHive）'
  }
  return reasonText(reason) ?? '原因不明'
}

export function useRe0Account() {
  const api = useMediaIntegrationsApi()
  const toast = useToast()
  const { confirm } = useConfirm()

  const account = shallowRef<Re0Account | null>(null)
  const loading = ref(false)
  const loadError = shallowRef<unknown>(null)
  const busy = ref<AccountAction | null>(null)
  const message = ref<string | null>(null)
  const challenge = shallowRef<Re0Authorization | null>(null)
  const callback = ref('')
  const callbackError = ref<string | null>(null)
  const pending = shallowRef<{ action: AccountAction; intent: WriteIntent<unknown> } | null>(null)

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    try {
      account.value = await api.re0Account()
    } catch (err) {
      loadError.value = err
      if (account.value) message.value = `重新读取授权状态失败：${errorLine(err)}`
    } finally {
      loading.value = false
    }
  }

  function clearChallenge(): void {
    challenge.value = null
    callback.value = ''
    callbackError.value = null
  }

  async function run(action: AccountAction, intent: WriteIntent<unknown>): Promise<void> {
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

  async function succeeded(action: AccountAction, result: unknown): Promise<void> {
    if (action === 'authorize') {
      // 授权页显示着的时候「去授权」按钮是收起的，走到这里时输入框一定是空的
      challenge.value = result as Re0Authorization
      // 账号进了「授权中」，版本号也加了：重读一次，断开、重新授权才用得上新版本
      await load()
      return
    }
    clearChallenge()
    const next = result as Re0Account
    account.value = next
    if (action === 'disconnect') {
      toast.success('已断开 HDHive 授权：只删了本机的令牌，HDHive 那边的授权要去站点上取消')
      return
    }
    if (next.state === 'ready') {
      toast.success(`已授权 HDHive 账号${next.masked_identity ? ` ${next.masked_identity}` : ''}`)
      return
    }
    message.value = `授权没完成：${confirmFailure(next.reason)}。请重新授权`
  }

  async function failed(action: AccountAction, err: unknown): Promise<void> {
    const code = codeOf(err)
    if (code === 'REVISION_CONFLICT') {
      await load()
      message.value = '授权状态刚变过（可能在别的页面操作过），已重新读取，请再点一次'
      return
    }
    if (action === 'confirm' && (code === 'RE0_CHALLENGE_EXPIRED' || code === 'NOT_FOUND')) {
      clearChallenge()
      await load()
      message.value = '这次授权已经失效（超过 10 分钟，或者已经重新发起过），请重新授权'
      return
    }
    if (action === 'confirm' && code === 'VALIDATION_ERROR') {
      callbackError.value =
        describeMediaError(err).fields.length > 0
          ? '贴的内容太长或格式不对，要贴跳转以后地址栏里的地址'
          : 'state 对不上：贴的不是这一次授权跳转到的地址'
      return
    }
    if (code === 'RE0_CHALLENGE_BUSY') {
      message.value = '另一个管理员正在授权 HDHive，等他做完或者 10 分钟后过期再试'
      return
    }
    if (isSearchReason(code)) {
      await load()
      message.value = `${ACTION_LABEL[action]}失败：${reasonText(code)}`
      return
    }
    message.value = `${ACTION_LABEL[action]}失败：${errorLine(err)}`
  }

  async function authorize(): Promise<void> {
    const current = account.value
    if (!current || busy.value) return
    await run('authorize', api.re0AuthorizeIntent(current))
  }

  async function finish(): Promise<void> {
    const ch = challenge.value
    if (!ch || busy.value) return
    const parsed = parseCallback(callback.value, ch.authorization_url)
    if (!parsed.ok) {
      callbackError.value = parsed.error
      return
    }
    callbackError.value = null
    await run('confirm', api.re0ConfirmIntent(ch, parsed.code, parsed.state))
  }

  async function disconnect(): Promise<void> {
    const current = account.value
    if (!current || busy.value) return
    const ok = await confirm({
      title: '断开 HDHive 授权？',
      message:
        '只删本机保存的令牌，HDHive 那边的授权不会撤销（要撤销去 HDHive 的账号设置里取消）。断开以后原生订阅不能用官方接口搜索和解锁。',
      okText: '断开',
      danger: true,
    })
    if (!ok) return
    await run('disconnect', api.re0DisconnectIntent(current))
  }

  async function resend(): Promise<void> {
    const p = pending.value
    if (!p || busy.value) return
    await run(p.action, p.intent)
  }

  function dismiss(): void {
    const p = pending.value
    if (p) forgetPending(p.intent.key)
    pending.value = null
  }

  return {
    account,
    loading,
    loadError,
    busy,
    message,
    challenge,
    callback,
    callbackError,
    pending,
    load,
    authorize,
    finish,
    disconnect,
    cancel: clearChallenge,
    resend,
    dismiss,
  }
}

export function useRe0Secret() {
  const api = useMediaIntegrationsApi()
  const store = useNativeConfig()
  const toast = useToast()
  const { confirm } = useConfirm()

  const secret = ref('')
  const busy = ref<SecretAction | null>(null)
  const message = ref<string | null>(null)
  const pending = shallowRef<{ action: SecretAction; intent: WriteIntent<unknown> } | null>(null)
  const configured = computed(() => store.secretStatus.re0 === true)

  async function run(action: SecretAction, intent: WriteIntent<unknown>): Promise<void> {
    busy.value = action
    message.value = null
    try {
      await api.send(intent)
      pending.value = null
      if (action === 'save') secret.value = ''
      toast.success(action === 'save' ? '已保存 HDHive 应用密钥' : '已撤销 HDHive 应用密钥')
      // 配置里的密钥引用和版本号都变了
      await store.load()
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = { action, intent }
        return
      }
      pending.value = null
      if (codeOf(err) === 'REVISION_CONFLICT') {
        await store.load()
        message.value = '配置刚被改过，已重新读取，请再点一次'
        return
      }
      message.value = errorLine(err)
    } finally {
      busy.value = null
    }
  }

  async function save(): Promise<void> {
    const value = secret.value.trim()
    if (!value || busy.value) return
    await run(
      'save',
      api.credentialIntent('re0', store.revision, { app_secret: value }, '保存 HDHive 应用密钥'),
    )
  }

  async function revoke(): Promise<void> {
    const reference = store.values?.search?.re0?.credential_ref
    if (!reference || busy.value) return
    const ok = await confirm({
      title: '撤销 HDHive 应用密钥？',
      message: '撤销以后官方接口用不了，已授权的账号也要重新授权。',
      okText: '撤销',
      danger: true,
    })
    if (!ok) return
    await run(
      'revoke',
      api.revokeCredentialIntent('re0', store.revision, reference, '撤销 HDHive 应用密钥'),
    )
  }

  async function resend(): Promise<void> {
    const p = pending.value
    if (!p || busy.value) return
    await run(p.action, p.intent)
  }

  function dismiss(): void {
    const p = pending.value
    if (p) forgetPending(p.intent.key)
    pending.value = null
  }

  return { secret, busy, message, pending, configured, save, revoke, resend, dismiss }
}
