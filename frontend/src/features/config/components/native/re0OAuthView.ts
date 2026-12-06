// features/config/components/native/re0OAuthView.ts —— HDHive 官方接口授权卡片的显示规则（设计 6.6「HDHive」）
// 后端：services/media_workflows/search/re0_account.py、admin/routes_media_re0.py。
// 应用 ID 和回调地址存在全局配置的 search.re0；应用密钥走 POST /search/credentials/re0（配置里只留引用）。
// 授权：POST /authorize 拿到授权页地址（state 在地址里，10 分钟有效）→ 用户在 HDHive 同意 →
// 浏览器跳到回调地址（这个项目没有接回调的页面，打不开也没关系）→ 用户把地址栏贴回来 → POST /confirm。
// 应用 ID、回调地址、密钥、站点任一项变了，已授权的账号都要重新授权（RE0_APPLICATION_CHANGED）。
import type { Re0Account } from '@/types/media'
import { reasonText } from './nativeText'
import { re0EffectiveMode, type Re0Saved } from './re0View'
import type { SectionErrors, SectionOptions } from './useConfigSection'

export interface Re0AppDraft {
  client: string
  redirect: string
}

/** 和后端 ServiceUrl 一样：http(s)、有主机名、不带账号密码、查询串和 # */
function validRedirect(value: string): boolean {
  if (value.includes('?') || value.includes('#')) return false
  let url: URL
  try {
    url = new URL(value)
  } catch {
    return false
  }
  return (
    (url.protocol === 'http:' || url.protocol === 'https:') &&
    url.hostname !== '' &&
    url.username === '' &&
    url.password === ''
  )
}

export const re0AppSection: SectionOptions<Re0AppDraft> = {
  read: (values) => ({
    client: values.search?.re0?.client_id ?? '',
    redirect: values.search?.re0?.redirect_uri ?? '',
  }),
  patch: (base, draft) => {
    const re0: Record<string, unknown> = {}
    const client = draft.client.trim()
    const redirect = draft.redirect.trim()
    if (client !== base.client) re0.client_id = client || null
    if (redirect !== base.redirect) re0.redirect_uri = redirect || null
    return Object.keys(re0).length > 0 ? { search: { re0 } } : null
  },
  validate: (draft) => {
    const errors: SectionErrors<Re0AppDraft> = {}
    const redirect = draft.redirect.trim()
    if (redirect && !validRedirect(redirect)) {
      errors.redirect = '填 http:// 或 https:// 开头的完整地址，不能带 ? 和 #'
    }
    return errors
  },
  labels: { client: '应用 ID', redirect: '回调地址' },
  fields: { 'search.re0.client_id': 'client', 'search.re0.redirect_uri': 'redirect' },
  description: '保存 HDHive 授权应用',
  saved: '已保存 HDHive 授权应用',
}

type Tone = 'ok' | 'warn' | 'idle'

export const ACCOUNT_BADGE: Record<Re0Account['state'], { label: string; tone: Tone }> = {
  unconfigured: { label: '没配应用', tone: 'idle' },
  disconnected: { label: '没授权', tone: 'idle' },
  authorizing: { label: '授权中', tone: 'warn' },
  ready: { label: '已授权', tone: 'ok' },
  reauth_required: { label: '要重新授权', tone: 'warn' },
  error: { label: '用不了', tone: 'warn' },
}

const SCOPES: Record<string, string> = {
  query: '搜索',
  unlock: '解锁',
  vip: '会员信息',
  meta: '影片资料',
}

/**
 * 授权状态那一行。authorizing 时本页手上没有这次授权（刷新或换了页面，授权页地址只在发起的
 * 那次回复里），接不上，只能重新发起。
 */
export function accountLine(account: Re0Account, hasChallenge: boolean): string {
  const reason = reasonText(account.reason)
  switch (account.state) {
    case 'unconfigured':
      return '还没配好授权应用：要填应用 ID、回调地址和应用密钥'
    case 'disconnected':
      return '还没授权 HDHive 账号'
    case 'authorizing':
      return hasChallenge
        ? '正在授权：按下面的步骤做完'
        : '有一次授权没做完（刷新或换了页面就接不上了），重新点「重新授权」'
    case 'ready': {
      const scopes = account.scopes.map((s) => SCOPES[s] ?? s)
      const who = account.masked_identity ? `账号 ${account.masked_identity}` : '账号'
      return `已授权${who}${scopes.length > 0 ? `，权限：${scopes.join('、')}` : ''}`
    }
    case 'reauth_required':
      return `要重新授权：${reason ?? '授权失效了'}`
    case 'error':
      return `用不了：${reason ?? '原因不明'}`
  }
}

export interface OAuthNote {
  role: 'unverified' | 'auto-api'
  text: string
}

/**
 * 授权卡片上的提醒，一次最多一条。官方接口没核实（当前发行版）时，按 HDHive 现在实际走的方式说搜不搜得了；
 * 「自动」又没配 Bot 用户名时，应用 ID、回调地址、密钥填了任何一项就改走官方接口（search_sites.py 里官方接口
 * 要授权好了才能搜），应用没配好以前先说一声，免得配着配着 HDHive 就搜不了了。
 */
export function oauthNote(
  account: Re0Account | null,
  re0: Re0Saved | null | undefined,
): OAuthNote | null {
  if (account?.reason === 'SEARCH_PROTOCOL_UNVERIFIED') {
    return {
      role: 'unverified',
      text:
        re0EffectiveMode(re0) === 'api'
          ? '官方接口要等以后的版本才能授权。现在 HDHive 走的是官方接口，搜不了；要搜就把上面的搜索方式改成「网页」或「Telegram Bot」。'
          : '官方接口要等以后的版本才能授权；应用信息先存着，不影响现在的搜索。',
    }
  }
  const auto = (re0?.access_mode ?? 'auto') === 'auto' && !re0?.bot_username
  if (account?.state === 'unconfigured' && auto) {
    return {
      role: 'auto-api',
      text: '搜索方式是「自动」时，这里应用 ID、回调地址、密钥填了任何一项，HDHive 就改走官方接口，授权好以前搜不了。',
    }
  }
  return null
}

export const canAuthorize = (account: Re0Account) =>
  account.state === 'disconnected' ||
  account.state === 'reauth_required' ||
  account.state === 'authorizing'

/** 有过授权（本机存着令牌或身份）就能断开；没配应用时也能断开以前授权过的账号 */
export const canDisconnect = (account: Re0Account) =>
  account.masked_identity !== null ||
  account.state === 'ready' ||
  account.state === 'reauth_required' ||
  account.state === 'authorizing'

export type CallbackResult =
  | { ok: true; code: string; state: string }
  | { ok: false; error: string }

function stateOf(authorizationUrl: string): string | null {
  try {
    return new URL(authorizationUrl).searchParams.get('state')
  } catch {
    return null
  }
}

function paramsOf(text: string): URLSearchParams | 'broken' | null {
  if (/^https?:\/\//i.test(text)) {
    try {
      return new URL(text).searchParams
    } catch {
      return 'broken'
    }
  }
  if (/(^|[?&])(code|error)=/.test(text)) {
    return new URLSearchParams(text.slice(text.indexOf('?') + 1))
  }
  return null
}

/**
 * 用户贴回来的东西：跳转后的完整地址、只有查询串，或者只有授权码。
 * 地址里的 state 要和这次授权页里的一样（贴错了别的授权的回调，后端也会拒绝）；只贴授权码时用授权页里的 state。
 */
export function parseCallback(input: string, authorizationUrl: string): CallbackResult {
  const text = input.trim()
  if (!text) return { ok: false, error: '贴上跳转以后的完整地址，或者只贴授权码' }
  const expected = stateOf(authorizationUrl)
  const params = paramsOf(text)
  if (params === 'broken') return { ok: false, error: '贴的地址不完整，再复制一次地址栏' }
  if (params === null) {
    if (/\s/.test(text)) return { ok: false, error: '授权码里不能有空格，贴的可能不对' }
    if (!expected) return { ok: false, error: '这次授权的地址里没有 state，请重新授权' }
    return { ok: true, code: text, state: expected }
  }
  const denied = params.get('error')
  if (denied) {
    return { ok: false, error: `HDHive 没有给授权：${params.get('error_description') || denied}` }
  }
  const code = params.get('code')
  if (!code) return { ok: false, error: '这个地址里没有授权码，要贴同意授权以后跳转到的那个地址' }
  const state = params.get('state') ?? expected
  if (!state) return { ok: false, error: '这次授权的地址里没有 state，请重新授权' }
  if (expected && state !== expected) {
    return {
      ok: false,
      error: '这个地址不是这一次授权的（state 对不上），请用刚打开的授权页重新同意',
    }
  }
  return { ok: true, code, state }
}
