// features/crawler/searchProviders.ts —— 外部站搜索 provider 常量与校验
// 结构沿用 userscript 的 setting.list：[name, urlTemplate]，url 字段语义是模板，%s 占位。
// DEFAULT_SEARCH_PROVIDERS 是前端兜底；实际值由 settings.load/save 可配置化。
// normalizeSearchProviders() 完整镜像后端强校验规则（spec 数据合同 SearchProvider）。

export interface SearchProvider {
  name: string
  /** URL 模板，%s 处替换为已编码的搜索词（番号优先，缺则标题） */
  url: string
}

export const DEFAULT_SEARCH_PROVIDERS: readonly SearchProvider[] = [
  { name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' },
  { name: 'JavBus', url: 'https://www.javbus.com/search/%s' },
  { name: 'JavLib', url: 'https://www.javlibrary.com/cn/vl_searchbyid.php?keyword=%s' },
  { name: 'missav', url: 'https://missav.com/search/%s' },
] as const

const MAX_PROVIDERS = 12
const NAME_MIN = 1
const NAME_MAX = 24
const URL_MAX = 1024

// 控制字符（含 CR/LF 与 DEL）检测。
const CONTROL_CHARS = /[\u0000-\u001f\u007f]/

function countPlaceholders(url: string): number {
  return url.split('%s').length - 1
}

/**
 * 单个 provider 归一化：trim + 完整校验。合法返回 {name,url}，非法返回 null。
 * 规则镜像后端：name trim 1-24、name/url 禁控制字符、url trim ≤1024、
 * 必须 http(s):// 开头、必须且只能一个 %s，拒 javascript:/data:/file:/空/无或多占位。
 */
export const MAX_SEARCH_PROVIDERS = MAX_PROVIDERS

/** 与 normalizeSearchProvider 同一套规则，说清楚这一行为什么会被丢掉；合法时返回 null。 */
export function searchProviderProblem(raw: { name?: unknown; url?: unknown }): string | null {
  const rawName = typeof raw.name === 'string' ? raw.name : ''
  const rawUrl = typeof raw.url === 'string' ? raw.url : ''
  if (CONTROL_CHARS.test(rawName) || CONTROL_CHARS.test(rawUrl)) return '名称或 URL 里有换行等控制字符'
  const name = rawName.trim()
  const url = rawUrl.trim()
  if (name.length < NAME_MIN) return '缺站点名称'
  if (name.length > NAME_MAX) return `名称最多 ${NAME_MAX} 个字`
  if (!url) return '缺 URL 模板'
  if (url.length > URL_MAX) return 'URL 太长'
  if (!/^https?:\/\//i.test(url)) return 'URL 要以 http:// 或 https:// 开头'
  if (countPlaceholders(url) !== 1) return 'URL 里要有且只有一个 %s（打开时换成番号）'
  return null
}

export function normalizeSearchProvider(raw: unknown): SearchProvider | null {
  if (typeof raw !== 'object' || raw === null) return null
  const obj = raw as Record<string, unknown>
  const rawName = typeof obj.name === 'string' ? obj.name : ''
  const rawUrl = typeof obj.url === 'string' ? obj.url : ''
  // 控制字符（含首尾 CR/LF）在 trim 前检测，避免 trim 掉尾部 CR 后漏判。
  if (CONTROL_CHARS.test(rawName) || CONTROL_CHARS.test(rawUrl)) return null
  const name = rawName.trim()
  const url = rawUrl.trim()
  if (name.length < NAME_MIN || name.length > NAME_MAX) return null
  if (url.length === 0 || url.length > URL_MAX) return null
  if (!/^https?:\/\//i.test(url)) return null
  if (countPlaceholders(url) !== 1) return null
  return { name, url }
}

/**
 * provider 列表归一化：逐项校验、按 name.lower() 去重保留第一次、最多 12 个。
 * 非数组或全部非法时返回空数组，由调用方决定是否回退默认。
 */
export function normalizeSearchProviders(raw: unknown): SearchProvider[] {
  if (!Array.isArray(raw)) return []
  const out: SearchProvider[] = []
  const seen = new Set<string>()
  for (const item of raw) {
    if (out.length >= MAX_PROVIDERS) break
    const p = normalizeSearchProvider(item)
    if (!p) continue
    const key = p.name.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    out.push(p)
  }
  return out
}

/** 用已编码搜索词填充模板；term 必须为原始词，本函数负责 encodeURIComponent（只替换第一个 %s）。 */
export function buildSearchUrl(template: string, term: string): string {
  return template.replace('%s', encodeURIComponent(term))
}

// 唯一允许的本地 BFF 相对路径前缀（海报封面等同源受信内容）。
// 不默认放行任意相对路径，只显式白名单 crawler BFF cover/资源路径。
const BFF_RELATIVE_PREFIX = '/admin/crawler/api/'

/**
 * 渲染前最后一道防线：放行 http(s) 绝对 URL 与显式白名单的本地 BFF 相对路径
 * （/admin/crawler/api/...，如海报封面），其余（javascript:/data:/file:/其它相对/空）
 * 一律返回空串，交由调用方决定不渲染 <a>/<video>/<img>。与后端 URL sanitizer 语义对齐。
 */
export function safeExternalUrl(value: string | null | undefined): string {
  if (typeof value !== 'string') return ''
  const trimmed = value.trim()
  if (!trimmed) return ''
  if (CONTROL_CHARS.test(trimmed)) return ''
  // 显式白名单：同源 BFF 相对路径（不含协议相对 //host 形式）。
  if (trimmed.startsWith(BFF_RELATIVE_PREFIX) && !trimmed.startsWith('//')) return trimmed
  let parsed: URL
  try {
    parsed = new URL(trimmed)
  } catch {
    return ''
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return ''
  return trimmed
}
