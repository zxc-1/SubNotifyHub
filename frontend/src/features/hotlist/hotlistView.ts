// features/hotlist/hotlistView.ts —— 热榜订阅的展示模型（我的订阅货架 / 发现榜单 / 新订阅默认规则 / 条目抽屉共用）
// 口径依据 douban_hotlist/：这个定制版没有热榜 Telegram 推送（runtime.py），轮询只给新进入窗口、未忽略、
// 符合 auto_rules 的条目建 MediaHelp 订阅。规则决定的是「哪些条目会自动建订阅」，详见方案 §7.3。
import type { AddSubscriptionResult, AutoRules, BackfillResult, Builtin, MutationResult, Snapshot, Subscription, SubscriptionPrecondition } from './api'
import { formatDateTime } from '@/utils/format'
import { normalizeRules } from './utils'

// ============ 规则 chip ============

export interface RuleTag {
  /** 前缀文字，如「评分」「标题含」；年份这类只有值的为空串 */
  label: string
  /** 加粗的值，如「≥ 7」「科幻 / 悬疑」 */
  value?: string
  /** 值后面的文字，如「名」「年」「等 4 个」 */
  suffix?: string
  /** 悬停说明：完整列表，或为什么不生效 */
  title?: string
  /** 后端不读的旧字段：删除线 +「不生效」 */
  off?: boolean
  /** 没有任何有效规则 */
  none?: boolean
}

const REGION_LABELS: Record<string, string> = { cn: '中国', us: '美国', kr: '韩国', jp: '日本', uk: '英国' }

const list = (v: unknown): string[] => (Array.isArray(v) ? v.map((x) => String(x ?? '').trim()).filter(Boolean) : [])

/** 列表 chip：最多露三个词，其余写「等 N 个」，完整列表进 title */
function listTag(label: string, words: string[]): RuleTag {
  const shown = words.slice(0, 3).join(' / ')
  return { label, value: shown, suffix: words.length > 3 ? `等 ${words.length} 个` : undefined, title: words.join(' / ') }
}

/** 与 douban_hotlist/rules.py needs_subject_meta 一致：这些规则要先抓豆瓣条目详情 */
function needsMeta(r: AutoRules): boolean {
  return !!r.media || r.year_min != null || r.year_max != null || list(r.tag_white).length > 0 || list(r.tag_black).length > 0
}

function yearTag(min: number | undefined, max: number | undefined): RuleTag | null {
  if (min != null && max != null) return { label: '', value: `${min}–${max}`, suffix: '年' }
  if (min != null) return { label: '', value: String(min), suffix: '年及以后' }
  if (max != null) return { label: '', value: String(max), suffix: '年及以前' }
  return null
}

/**
 * 规则 chip，顺序与判断顺序一致。topN 是订阅上旧的 top_n：仅当没有 auto_top_n 时兜底，null 明确不限。
 * 「拦截无评分」只在设了最低评分时起作用（_match_min_rating），没设就不列。
 */
export function ruleTags(rules: AutoRules | null | undefined, opts: { topN?: number | null } = {}): RuleTag[] {
  const r = normalizeRules(rules)
  const tags: RuleTag[] = []
  if (r.min_rating != null) {
    tags.push({ label: '评分', value: `≥ ${r.min_rating}` })
    if (r.block_unrated) tags.push({ label: '拦截无评分', title: '还没有豆瓣评分的条目也不建订阅' })
  }
  const topN = Object.prototype.hasOwnProperty.call(rules ?? {}, 'auto_top_n') ? Number(r.auto_top_n) || 0 : opts.topN || 0
  if (topN > 0) tags.push({ label: '前', value: String(topN), suffix: '名', title: `只处理榜单前 ${topN} 名` })
  if (r.media === 'movie') tags.push({ label: '仅电影' })
  else if (r.media === 'tv') tags.push({ label: '仅剧集' })
  const year = yearTag(r.year_min, r.year_max)
  if (year) tags.push(year)
  if (list(r.kw_white).length) tags.push(listTag('标题含', list(r.kw_white)))
  if (list(r.kw_black).length) tags.push(listTag('标题不含', list(r.kw_black)))
  if (list(r.tag_white).length) tags.push(listTag('类型含', list(r.tag_white)))
  if (list(r.tag_black).length) tags.push(listTag('类型不含', list(r.tag_black)))
  if (r.strict_meta === false && needsMeta(r)) tags.push({ label: '详情缺失时放行', title: '抓不到条目详情时，类型 / 年份 / 类型标签规则直接放行' })
  if (!tags.length) tags.push({ label: '无过滤 · 新上榜条目都会建订阅', none: true })
  if (r.region) {
    tags.push({ label: '地区', value: REGION_LABELS[r.region] ?? r.region, off: true, title: '旧地区标记仅展示，不参与筛选' })
  }
  return tags
}

/** 订阅卡片的规则 chip：auto_rules + 旧 top_n 兜底。暂停是订阅状态，由卡片头部和提示条显示，不进 chip */
export function subscriptionTags(sub: Subscription): RuleTag[] {
  const f = sub.filters ?? {}
  return ruleTags(f.auto_rules, { topN: Number(f.top_n) || 0 })
}

/** 与 douban_hotlist/rules.py _bool 一致：认 bool 和 "1/true/yes/on"、"0/false/no/off"，其余取 fallback */
function readBool(v: unknown, fallback: boolean): boolean {
  if (v === null || v === undefined) return fallback
  if (typeof v === 'boolean') return v
  const s = String(v).trim().toLowerCase()
  if (['1', 'true', 'yes', 'y', 'on'].includes(s)) return true
  if (['0', 'false', 'no', 'n', 'off'].includes(s)) return false
  return fallback
}

/**
 * 订阅是否暂停：以后端 list 接口算好的 paused 为准（rules.py read_paused）；没有时按
 * notify_new_items → notify_new → notify 回退，值为 false 即暂停。暂停时轮询不为它自动建订阅，手动补抓不受影响。
 */
export function isPaused(sub: Subscription): boolean {
  if (typeof sub.paused === 'boolean') return sub.paused
  const f = sub.filters ?? {}
  return !readBool(f.notify_new_items, readBool(f.notify_new, readBool(f.notify, true)))
}

/** 不归默认规则管、应用默认规则时原样保留的规则（类型标签在 Telegram 里设置；地区不生效） */
export function keptRuleTags(sub: Subscription): RuleTag[] {
  const r = normalizeRules(sub.filters?.auto_rules)
  const tags: RuleTag[] = []
  if (list(r.tag_white).length) tags.push(listTag('类型含', list(r.tag_white)))
  if (list(r.tag_black).length) tags.push(listTag('类型不含', list(r.tag_black)))
  if (r.region) tags.push({ label: '地区', value: REGION_LABELS[r.region] ?? r.region, off: true })
  return tags
}

// ============ 会话 / 抓取状态 / 轮询间隔 ============

/** 推送目标人话化：等于 TG_CHAT_ID 的为「默认会话」，群组（负数 id）与私聊只露尾号，完整 id 进 title */
export function chatLabel(chatId: number | string, prefChatId: number | string | null | undefined): { text: string; title: string } {
  const id = String(chatId)
  const title = `Chat ID ${id}`
  if (prefChatId && id === String(prefChatId)) return { text: '默认会话', title }
  return { text: `${Number(chatId) < 0 ? '群组' : '私聊'} ···${id.slice(-4)}`, title }
}

export type FetchState = 'pending' | 'ok' | 'error'

export const FETCH_STATE: Record<FetchState, { text: string; tone: string }> = {
  pending: { text: '等待首次抓取', tone: '' },
  ok: { text: '抓取正常', tone: 'tone-ok' },
  error: { text: '抓取失败', tone: 'tone-err' },
}

/** 最近一次抓取失败的时间晚于最近一次成功即为失败；两者都没有为等待首次抓取 */
export function fetchState(snap: Snapshot | null | undefined): FetchState {
  const ok = Number(snap?.last_success_ts ?? 0) || 0
  const err = Number(snap?.last_error_ts ?? 0) || 0
  if (err > ok) return 'error'
  return ok > 0 ? 'ok' : 'pending'
}

const FETCH_REASON: Record<string, string> = { fetch_exception: '请求出错', empty_parse: '没有解析到条目' }
const DETAIL_MAX = 80

/** 失败原因（poller_flow.py update_snapshot_error 写入的 reason / detail）；没有失败为 null */
export function fetchError(snap: Snapshot | null | undefined): { reason: string; detail: string; full: string } | null {
  if (fetchState(snap) !== 'error') return null
  const full = String(snap?.last_error_detail ?? '').trim()
  return {
    reason: FETCH_REASON[String(snap?.last_error_reason ?? '')] ?? '抓取失败',
    detail: full.length > DETAIL_MAX ? `${full.slice(0, DETAIL_MAX)}…` : full,
    full,
  }
}

/** HOTLIST_POLL_INTERVAL_SEC 写成人话；轮询带 ±10% 抖动，所以说「约」 */
export function pollIntervalText(sec: number | null | undefined): string {
  const s = Number(sec) > 0 ? Number(sec) : 3600
  if (s < 3600) return `约每 ${Math.max(1, Math.round(s / 60))} 分钟`
  const h = Math.round((s / 3600) * 10) / 10
  return h === 1 ? '约每小时' : `约每 ${h} 小时`
}

// ============ 补抓 ============

/** 订阅的页大小（filters.page_size，TG 端可改），与后端 read_page_size 一样：缺省 / 非正数为 20，夹在 1–100 */
function readPageSize(v: unknown): number {
  const raw = Math.floor(Number(v) || 0)
  return raw > 0 ? Math.min(100, raw) : 20
}

/** 下一次补抓的名次范围：从 backfill_cursor 起一页 */
export function backfillRange(sub: Subscription): { from: number; to: number } {
  const f = sub.filters ?? {}
  const start = Math.max(0, Math.floor(Number(sub.backfill_cursor ?? f.backfill_cursor) || 0))
  return { from: start + 1, to: start + readPageSize(f.page_size) }
}

export function backfillLabel(sub: Subscription): string {
  const { from, to } = backfillRange(sub)
  return `补抓第 ${from}–${to} 名`
}

/** 补抓结果的提示：成功 / 失败 / 不符合规则各几个；到了榜单末尾单独说（这时后端不推进游标） */
export function backfillToast(r: BackfillResult): { tone: 'success' | 'warn' | 'info'; text: string } {
  const start = Number(r.start) || 0
  if (r.empty) {
    if (r.wrapped) return { tone: 'info', text: `第 ${start} 名之后没有条目了，下次补抓从第 1 名重新开始，已建过订阅的会跳过` }
    return { tone: 'info', text: start > 0 ? `第 ${start} 名之后没有条目了，已到榜单末尾` : '这个榜单现在没有条目' }
  }
  const range = `第 ${start + 1}–${start + (Number(r.fetched) || 0)} 名`
  const ok = Number(r.created_ok) || 0
  const fail = Number(r.created_fail) || 0
  const skipped = Number(r.rule_rejected ?? r.skipped) || 0
  const already = Number(r.already_subscribed ?? r.already) || 0
  const pending = Number(r.metadata_pending) || 0
  if (already && !ok && !fail && !skipped && !pending) return { tone: 'success', text: `${range}：都已建过订阅` }
  const parts = [ok && `订阅成功 ${ok} 个`, fail && `失败 ${fail} 个`, skipped && `不符合规则 ${skipped} 个`, already && `之前已建过 ${already} 个`, pending && `待补资料 ${pending} 个，符合条件后由后续轮询尝试`].filter(Boolean)
  return { tone: fail || pending ? 'warn' : 'success', text: `${range}：${parts.length ? parts.join('，') : '没有符合规则的条目'}` }
}

/** 0 是有效版本；缺少版本的旧响应保持兼容，由服务端拒绝没有前置条件的写入。 */
export function subscriptionPrecondition(sub: Subscription | null): SubscriptionPrecondition | undefined {
  if (sub?.rules_version == null) return undefined
  return { expected_version: sub.rules_version, ...(sub.generation != null ? { expected_generation: sub.generation } : {}) }
}

/** 秒级 UTC 时间戳按全站既有的浏览器本地时间显示。 */
export function hotlistTimestamp(ts: number | string | null | undefined): string {
  if (!ts) return '—'
  const n = Number(ts)
  return formatDateTime(Number.isFinite(n) ? (n < 1e12 ? n * 1000 : n) : ts)
}

export function pendingReason(reason?: string): string {
  if (!reason) return '资料尚未补齐，暂时无法判断是否符合规则'
  const fields: Record<string, string> = { year: '年份', media_type_hint: '电影或剧集类型', tags: '类型标签' }
  const missing = [...reason.matchAll(/missing:([a-z_]+)/g)].map(m => fields[m[1]]).filter(Boolean)
  if (missing.length) return `缺少${missing.join('、')}资料，暂时无法判断是否符合规则`
  if (/captcha|blocked|rate_limit|cooldown|403|429/.test(reason)) return '资料来源暂时限制访问，等待后续重试'
  if (/uncertain/.test(reason)) return '上次订阅结果尚未确认，需要核对后再重试'
  if (/budget_exhausted/.test(reason)) return '多次订阅未成功，需要人工核对后再处理'
  return '资料获取或订阅处理尚未完成，等待后续重试'
}

/** 与 config_validation.validate_auto_rules 的数字范围和黑白名单冲突校验保持一致。 */
export function ruleValidationErrors(rules: AutoRules): string[] {
  const errors: string[] = []
  const validNumber = (value: unknown, min: number, max: number, integer = false) => {
    const n = Number(value)
    return typeof value !== 'boolean' && (typeof value === 'number' || (typeof value === 'string' && value.trim() !== '')) && Number.isFinite(n) && n >= min && n <= max && (!integer || Number.isInteger(n))
  }
  if (rules.min_rating != null && !validNumber(rules.min_rating, 0, 10)) errors.push('评分必须在 0–10 之间')
  if (rules.auto_top_n != null && !validNumber(rules.auto_top_n, 1, 100, true)) errors.push('前 N 名必须是 1–100 的整数')
  if ([rules.year_min, rules.year_max].some(v => v != null && !validNumber(v, 1, 9999, true))) errors.push('年份必须是 1–9999 的整数')
  if (rules.year_min != null && rules.year_max != null && Number(rules.year_min) > Number(rules.year_max)) errors.push('起始年份不能晚于结束年份')
  for (const [white, black, name] of [[rules.kw_white, rules.kw_black, '标题'], [rules.tag_white, rules.tag_black, '类型']] as const) {
    // 上下转换展开 ß / 连字等大小写等价形式；保留没有大写对应的土耳其语 dotless i。
    const folded = (v: string) => v.split('ı').map(part => part.toUpperCase().toLowerCase()).join('ı')
    const blocked = new Set(list(black).map(folded))
    if (list(white).some(v => blocked.has(folded(v)))) errors.push(`${name}黑白名单不能包含相同关键词`)
  }
  if (rules.media != null && !['movie', 'tv'].includes(rules.media)) errors.push('类型只能选择电影或剧集')
  return errors
}

/** 从暂停恢复的提示：暂停期间上榜、还没建订阅的有几个就说几个，并指向补抓（后端已把游标退回第 1 名时说明从头补） */
export function resumeToast(title: string, r: MutationResult | null | undefined): { text: string; long?: true } {
  const pending = Number(r?.paused_pending) || 0
  if (!pending) return { text: `已恢复「${title}」，下次检查起接着自动建订阅` }
  const how = r?.backfill_reset ? '点「补抓」从第 1 名起按规则补上，已建过的会跳过' : '可以点「补抓」按规则补上，已建过的会跳过'
  return { text: `已恢复「${title}」。暂停期间上榜的 ${pending} 个还没建订阅，${how}`, long: true }
}

// ============ 规则表单：合并 / 新订阅 / 差异 ============

/** 规则表单（默认规则页、编辑规则抽屉）管的字段；其余（tag_white / tag_black / region 等）保存时原样保留 */
export const MANAGED_RULE_KEYS = ['min_rating', 'block_unrated', 'auto_top_n', 'media', 'year_min', 'year_max', 'kw_white', 'kw_black', 'strict_meta'] as const

function cleanRules(rules: Record<string, unknown>): AutoRules {
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(rules)) {
    if (v === null || v === undefined || v === '') continue
    if (Array.isArray(v) && v.length === 0) continue
    out[k] = v
  }
  return out as AutoRules
}

/** 用表单里的字段覆盖 base 中表单管的部分，其余键原样保留 */
export function mergeManagedRules(base: AutoRules | null | undefined, managed: AutoRules): AutoRules {
  const out: Record<string, unknown> = { ...(base ?? {}) }
  const next = managed as Record<string, unknown>
  for (const k of MANAGED_RULE_KEYS) {
    delete out[k]
    if (next[k] !== undefined) out[k] = next[k]
  }
  return cleanRules(out)
}

/**
 * 写回订阅的 patch：auto_rules + top_n。top_n 与 auto_top_n 同步，改回「全部」时发 null——
 * 后端 patch 只有值为 null 才删键，旧 top_n 留着会继续截断（store_subscription_ops.py、rules.py）。
 */
export function rulesPatch(base: AutoRules | null | undefined, managed: AutoRules): { auto_rules: AutoRules; top_n: number | null } {
  const auto_rules = mergeManagedRules(base, managed)
  return { auto_rules, top_n: auto_rules.auto_top_n ?? null }
}

/** 新订阅（快速订阅 / 链接订阅）的 filters：复制一份默认规则；前 N 名同步写 top_n，扫描窗口才够大 */
export function newSubscriptionFilters(defaults: AutoRules | null | undefined): { auto_rules: AutoRules; notify_new_items: true; top_n?: number } | undefined {
  const auto_rules = cleanRules({ ...(defaults ?? {}) })
  if (!Object.keys(auto_rules).length) return undefined
  return auto_rules.auto_top_n ? { auto_rules, notify_new_items: true, top_n: auto_rules.auto_top_n } : { auto_rules, notify_new_items: true }
}

/**
 * 每次检查扫描的名次数：max(page_size, top_n)，上限 100（poller_flow.py _build_window_state）。
 * 后端看的是 filters.top_n；网页端写规则时 top_n 与 auto_top_n 同步，这里按 auto_top_n 算。
 */
export function scanWindow(rules: AutoRules | null | undefined, pageSize?: number | null): number {
  return Math.min(100, Math.max(readPageSize(pageSize), Number(rules?.auto_top_n) || 0))
}

// ============ 新增订阅的结果 ============

/** 订阅请求超时：订阅多半已经建好（带上当前前 N 名时后端可能还在处理），不能当失败让人重试 */
export const ADD_TIMEOUT_TEXT = '没等到订阅结果，后端可能还在处理。稍后刷新看看，先别重复点。'

/**
 * 新增订阅（快速订阅 / 链接订阅）成功后的提示。后端发现这个会话已订阅过时不覆盖（already_subscribed）；
 * 带上当前前 N 名时附上这次处理的结果，处理失败时订阅照样建好了。
 */
export function addResultToast(
  r: AddSubscriptionResult | null | undefined,
  okText: string,
): { tone: 'success' | 'warn' | 'info'; text: string; long?: true } {
  if (r?.already_subscribed) return { tone: 'info', text: '这个会话已经订阅过这个榜单，原有进度和规则都保留，没有改动', long: true }
  const cur = r?.include_current
  if (!cur) return { tone: 'success', text: okText }
  if (cur.error) return { tone: 'warn', text: `${okText}，但处理当前榜单没成功：${cur.error}`, long: true }
  const t = backfillToast(cur)
  return { tone: t.tone, text: `${okText} · ${t.text}`, long: true }
}

/** 长提示（带处理结果 / 已订阅过）多停留一会儿，来得及读完 */
export const LONG_TOAST_MS = 6000

export interface RuleDiffRow {
  label: string
  from: string
  to: string
}

const fmtRating = (v: unknown) => (v == null ? '不限' : String(Number(v)))
const fmtTopN = (v: number | null | undefined) => (v ? `前 ${v} 名` : '全部')
const fmtMedia = (v: unknown) => (v === 'movie' ? '仅电影' : v === 'tv' ? '仅剧集' : '不限')
const fmtYear = (r: AutoRules) => yearTag(r.year_min, r.year_max)?.value ?? '不限'
const fmtWords = (v: unknown, empty: string) => (list(v).length ? list(v).join(' / ') : empty)
const sameWords = (a: unknown, b: unknown) => JSON.stringify([...list(a)].sort()) === JSON.stringify([...list(b)].sort())

/** 订阅当前生效的规则与默认规则逐项比较（应用到已有订阅前预览）；前 N 名按实际生效值（含旧 top_n 兜底） */
export function ruleDiff(sub: Subscription, defaults: AutoRules | null | undefined): RuleDiffRow[] {
  const cur = normalizeRules(sub.filters?.auto_rules)
  const next = normalizeRules(defaults)
  const curTopN = Object.prototype.hasOwnProperty.call(sub.filters?.auto_rules ?? {}, 'auto_top_n') ? cur.auto_top_n || null : Number(sub.filters?.top_n) || null
  const rows: RuleDiffRow[] = []
  const push = (label: string, same: boolean, from: string, to: string) => {
    if (!same) rows.push({ label, from, to })
  }
  push('最低评分', fmtRating(cur.min_rating) === fmtRating(next.min_rating), fmtRating(cur.min_rating), fmtRating(next.min_rating))
  push('无评分条目', !!cur.block_unrated === !!next.block_unrated, cur.block_unrated ? '拦截' : '放行', next.block_unrated ? '拦截' : '放行')
  push('只取前 N 名', (curTopN || null) === (next.auto_top_n || null), fmtTopN(curTopN), fmtTopN(next.auto_top_n))
  push('类型', fmtMedia(cur.media) === fmtMedia(next.media), fmtMedia(cur.media), fmtMedia(next.media))
  push('上映年份', fmtYear(cur) === fmtYear(next), fmtYear(cur), fmtYear(next))
  push('标题含', sameWords(cur.kw_white, next.kw_white), fmtWords(cur.kw_white, '不限'), fmtWords(next.kw_white, '不限'))
  push('标题不含', sameWords(cur.kw_black, next.kw_black), fmtWords(cur.kw_black, '无'), fmtWords(next.kw_black, '无'))
  const strict = (r: AutoRules) => (r.strict_meta === false ? '放行' : '拦截')
  push('详情缺失时', strict(cur) === strict(next), strict(cur), strict(next))
  return rows
}

// ============ 榜单类型 / 分组 / 评分 ============

export type ListKind = 'movie' | 'tv' | 'show' | 'book' | 'mixed' | 'other'

const KINDS: Array<{ prefix: string; kind: ListKind; label: string; icon: string }> = [
  { prefix: 'movie_', kind: 'movie', label: '电影', icon: 'film' },
  { prefix: 'tv_', kind: 'tv', label: '剧集', icon: 'tv' },
  { prefix: 'show_', kind: 'show', label: '综艺', icon: 'mic' },
  { prefix: 'book_', kind: 'book', label: '图书', icon: 'book' },
  { prefix: 'subject_', kind: 'mixed', label: '综合', icon: 'fire' },
]

/** 按 list_key 前缀判断榜单类型（与后端 poller_flow._infer_pref_from_list_key 同一套前缀） */
export function listKind(listKey: string): { kind: ListKind; label: string; icon: string } {
  const k = String(listKey || '').toLowerCase()
  const hit = KINDS.find((x) => k.startsWith(x.prefix))
  return hit ? { kind: hit.kind, label: hit.label, icon: hit.icon } : { kind: 'other', label: '豆瓣片单', icon: 'list' }
}

/** 海报占位图标：电影 / 剧集 / 图书 */
export function posterKind(listKey: string): 'movie' | 'tv' | 'book' {
  const kind = listKind(listKey).kind
  if (kind === 'book') return 'book'
  return kind === 'tv' || kind === 'show' ? 'tv' : 'movie'
}

const GROUPS: Array<{ key: string; label: string; kinds: ListKind[] }> = [
  { key: 'movie', label: '电影', kinds: ['movie'] },
  { key: 'tv', label: '剧集', kinds: ['tv'] },
  { key: 'show', label: '综艺', kinds: ['show'] },
  { key: 'mixed', label: '综合与图书', kinds: ['mixed', 'book'] },
  { key: 'other', label: '其他', kinds: ['other'] },
]

/** 发现榜单分组；空组不出现，组内保持后端顺序（builtins.py） */
export function groupBuiltins(builtins: Builtin[]): Array<{ key: string; label: string; items: Builtin[] }> {
  return GROUPS.map((g) => ({ key: g.key, label: g.label, items: builtins.filter((b) => g.kinds.includes(listKind(b.key).kind)) })).filter((g) => g.items.length)
}

/** 评分分级：≥8 金色、≥6.5 浅灰、其余暗灰；没有评分为 null */
export function ratingInfo(score: number | string | null | undefined): { text: string; tone: string } | null {
  const v = Number(score)
  if (score == null || score === '' || !Number.isFinite(v) || v <= 0) return null
  return { text: v.toFixed(1), tone: v >= 8 ? 'is-hi' : v >= 6.5 ? 'is-mid' : '' }
}

// ============ 我的订阅筛选 ============

/** 订阅列表的一行：标题和抓取状态由页面按快照算好，筛选只做比较 */
export interface SubRow {
  sub: Subscription
  title: string
  state: FetchState
  kind: ListKind
}

export interface SubFilter {
  search: string
  status: '' | FetchState
  kind: '' | ListKind
}

function matchSearchKind(r: SubRow, f: SubFilter, q: string): boolean {
  if (f.kind && r.kind !== f.kind) return false
  return !q || r.title.toLowerCase().includes(q) || String(r.sub.list_key || '').toLowerCase().includes(q)
}

/** 搜索（标题或榜单 Key，不区分大小写）、抓取状态、类型同时生效，保持原顺序 */
export function filterSubRows(rows: SubRow[], f: SubFilter): SubRow[] {
  const q = f.search.trim().toLowerCase()
  return rows.filter((r) => matchSearchKind(r, f, q) && (!f.status || r.state === f.status))
}

/** 状态按钮上的数字：只按搜索和类型过滤，不受当前选中的状态影响 */
export function subStatusCounts(rows: SubRow[], f: SubFilter): Record<'all' | FetchState, number> {
  const q = f.search.trim().toLowerCase()
  const out = { all: 0, ok: 0, error: 0, pending: 0 }
  for (const r of rows) {
    if (!matchSearchKind(r, f, q)) continue
    out.all += 1
    out[r.state] += 1
  }
  return out
}

/** 类型筛选的选项：只列现有订阅里有的类型 */
export function subKindOptions(rows: SubRow[]): Array<{ value: ListKind; label: string }> {
  const present = new Set(rows.map((r) => r.kind))
  const order: Array<{ kind: ListKind; label: string }> = [...KINDS, { kind: 'other', label: '豆瓣片单' }]
  return order.filter((k) => present.has(k.kind)).map((k) => ({ value: k.kind, label: k.label }))
}
