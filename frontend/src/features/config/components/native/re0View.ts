// features/config/components/native/re0View.ts —— HDHive 面板原生卡片的显示规则（设计 6.6「HDHive」）
// 后端：services/media_workflows/config.py 的 Re0Config（access_mode、bot_username、client_id、
// redirect_uri、unlock），运行手册「点115、re0 与 Telegram 搜索」。搜索方式：
//   auto：配了 Bot 用户名先走 Bot；应用 ID、回调地址、密钥填了任何一项走官方接口；否则打开网页搜。
//   web：打开 re0 的普通搜索页；要登录或真人验证时在运行后端的电脑上用浏览器处理（要图形界面）。
//   telegram_bot：用「Telegram 用户账号」登录后向 Bot 搜（不填用户名就是 HDHiveBot）。
//   api：官方开放接口 + OAuth 授权，能按积分解锁；当前发行版没登记核实过的接口地址，配好也用不了。
import type { ChoiceOption } from '../FieldChoice.vue'
import { reasonText } from './nativeText'
import type { Re0Config, SearchSourceStatus } from '@/types/media'
import type { SectionErrors, SectionOptions } from './useConfigSection'

/** 存着的 search.re0 里决定实际搜索方式的几项（配置里可能整块没有） */
export type Re0Saved = Partial<
  Pick<Re0Config, 'access_mode' | 'bot_username' | 'client_id' | 'redirect_uri' | 'credential_ref'>
>

/**
 * HDHive 实际走哪种方式，和后端 SearchConfig.site_access_mode 一样：选了网页、Telegram Bot、官方接口
 * 就是那个；「自动」时配了 Bot 用户名走 Bot，应用 ID、回调地址、密钥填了任何一项走官方接口，都没有走网页。
 */
export function re0EffectiveMode(re0: Re0Saved | null | undefined): 'web' | 'telegram_bot' | 'api' {
  const mode = re0?.access_mode
  if (mode === 'web' || mode === 'telegram_bot' || mode === 'api') return mode
  if (re0?.bot_username) return 'telegram_bot'
  return re0?.client_id || re0?.redirect_uri || re0?.credential_ref ? 'api' : 'web'
}

export const ACCESS_MODES: ChoiceOption[] = [
  {
    value: 'auto',
    label: '自动',
    hint: '按配置挑',
    desc: '配了 Bot 用户名就先问 Bot；没配 Bot、但下面授权卡片里的应用 ID、回调地址、密钥填了任何一项，就走官方接口；都没有就打开网页搜。',
  },
  {
    value: 'web',
    label: '网页',
    hint: '打开搜索页',
    desc: '打开 re0 的普通搜索页读结果。站点要登录或真人验证时，要在运行后端的电脑上用浏览器处理一次（需要图形界面）。',
  },
  {
    value: 'telegram_bot',
    label: 'Telegram Bot',
    hint: '问 Bot',
    desc: '用「Telegram 用户账号」登录以后，在 Telegram 里向 Bot 搜，不用配频道。',
  },
  {
    value: 'api',
    label: '官方接口',
    hint: '要授权',
    desc: '用 HDHive 开放平台的接口和下面的授权搜，能按积分解锁。现在的版本还没核实接口地址，暂时用不了。',
  },
]

const MODE_LABEL: Record<string, string> = {
  web: '网页',
  telegram_bot: 'Telegram Bot',
  api: '官方接口',
}

export interface Re0SearchDraft {
  mode: string
  bot: string
  unlock: boolean
  points: string
  unlocks: string
}

const BOT_PATTERN = /^@?[A-Za-z][A-Za-z0-9_]{4,31}$/
const COUNT = /^\d+$/

export const re0SearchSection: SectionOptions<Re0SearchDraft> = {
  read: (values) => {
    const re0 = values.search?.re0
    return {
      mode: re0?.access_mode ?? 'auto',
      bot: re0?.bot_username ?? '',
      unlock: re0?.unlock?.enabled ?? false,
      points: String(re0?.unlock?.max_points_per_run ?? 0),
      unlocks: String(re0?.unlock?.max_unlocks_per_run ?? 0),
    }
  },
  patch: (base, draft) => {
    const re0: Record<string, unknown> = {}
    const unlock: Record<string, unknown> = {}
    if (draft.mode !== base.mode) re0.access_mode = draft.mode
    const bot = draft.bot.trim()
    if (bot !== base.bot) re0.bot_username = bot || null
    if (draft.unlock !== base.unlock) unlock.enabled = draft.unlock
    if (draft.points.trim() !== base.points) unlock.max_points_per_run = Number(draft.points)
    if (draft.unlocks.trim() !== base.unlocks) unlock.max_unlocks_per_run = Number(draft.unlocks)
    if (Object.keys(unlock).length > 0) re0.unlock = unlock
    return Object.keys(re0).length > 0 ? { search: { re0 } } : null
  },
  validate: (draft) => {
    const errors: SectionErrors<Re0SearchDraft> = {}
    const bot = draft.bot.trim()
    if (bot && !BOT_PATTERN.test(bot)) {
      errors.bot = '字母开头，5–32 位字母、数字或下划线，前面可以带 @'
    }
    if (!COUNT.test(draft.points.trim())) errors.points = '填 0 或正整数'
    if (!COUNT.test(draft.unlocks.trim())) errors.unlocks = '填 0 或正整数'
    return errors
  },
  labels: {
    mode: '搜索方式',
    bot: 'Bot 用户名',
    unlock: '允许解锁',
    points: '每轮最多积分',
    unlocks: '每轮最多解锁',
  },
  fields: {
    'search.re0.access_mode': 'mode',
    'search.re0.bot_username': 'bot',
    'search.re0.unlock.max_points_per_run': 'points',
    'search.re0.unlock.max_unlocks_per_run': 'unlocks',
  },
  description: '保存 HDHive 的搜索方式和解锁预算',
  saved: '已保存 HDHive 的搜索方式和解锁预算',
}

export interface SourceLine {
  text: string
  tone: 'ok' | 'warn' | 'idle'
  url: string | null
}

/** GET /search/sources 里 re0 那一行：现在走哪种方式、能不能搜 */
export function re0SourceLine(source: SearchSourceStatus | undefined): SourceLine {
  if (!source) return { text: '读不到搜索来源的状态', tone: 'idle', url: null }
  if (!source.in_plan || !source.enabled) {
    const where = source.in_plan ? '在搜索来源里关着' : '没在搜索来源里'
    return {
      text: `${where}：订阅不会搜 HDHive，要先在集成总线的「资源搜索」面板里打开它`,
      tone: 'idle',
      url: null,
    }
  }
  const mode = source.access_mode ? MODE_LABEL[source.access_mode] : null
  if (!source.available) {
    return {
      text: `用不了：${reasonText(source.reason) ?? '原因不明'}`,
      tone: 'warn',
      url: source.user_entry_url ?? null,
    }
  }
  return {
    text: mode ? `现在走${mode}，可以搜` : '可以搜',
    tone: 'ok',
    url: source.user_entry_url ?? null,
  }
}
