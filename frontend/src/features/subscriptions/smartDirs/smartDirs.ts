// features/subscriptions/smartDirs/smartDirs.ts —— TMDB 智能目录（MediaHelp 旧格式）的编辑模型
// 后端 GET / PUT /organization/legacy-rules 存整张表：目录名 → 规则，按 MediaHelp 原表单保存。
// 没给的字段、显式 null 和 0 各不相同（directory_rule_models.py 的 preserve_supplied_fields），
// 所以编辑时只写改过的字段，其余原样带回。条件是「字段 → 逗号分开的值」，! 开头是排除。
// 匹配时优先级数字小的先试，一样的按表里的顺序，第一条条件全符合的规则决定放哪个目录。
import type { OrganizationDictionaryName } from '@/api/media/organization'
import type { LegacyDirectoryInput } from '@/types/media'

export type MediaKind = 'movie' | 'tv'
export const MEDIA_KINDS: readonly MediaKind[] = ['movie', 'tv']
export const MEDIA_LABELS: Record<MediaKind, string> = { movie: '电影', tv: '剧集' }

/** 后端存的一条规则，字段原样 */
export type RawDirectory = Record<string, unknown>
export interface SmartDirEntry {
  name: string
  dir: RawDirectory
}
/** 后端一次最多存 200 条（directory_rule_models.MAX_DIRECTORIES） */
export const MAX_SMART_DIRS = 200

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const hasOwn = (table: object, key: string): boolean =>
  Object.prototype.hasOwnProperty.call(table, key)
const own = <T>(table: Record<string, T>, key: string): T | undefined =>
  hasOwn(table, key) ? table[key] : undefined
const text = (value: unknown): string | null => (typeof value === 'string' && value ? value : null)
const positive = (value: unknown): number | null =>
  typeof value === 'number' && value > 0 ? value : null

export function entriesOf(map: Record<string, unknown> | null | undefined): SmartDirEntry[] {
  return Object.entries(map ?? {}).map(([name, dir]) => ({ name, dir: isRecord(dir) ? dir : {} }))
}

/** 写回后端的表。JS 对象会把纯数字的键排到最前，这种目录名同优先级时先后可能变 */
export function mapOf(entries: readonly SmartDirEntry[]): Record<string, LegacyDirectoryInput> {
  // 字段原样带回，类型上按写入格式算
  return Object.fromEntries(entries.map((e) => [e.name, e.dir as unknown as LegacyDirectoryInput]))
}

export function priorityOf(dir: RawDirectory): number {
  return typeof dir.priority === 'number' && Number.isFinite(dir.priority)
    ? dir.priority
    : Number.POSITIVE_INFINITY
}

/** 显示顺序就是匹配顺序：优先级小的在前，一样的按表里的顺序 */
export function displayOrder(entries: readonly SmartDirEntry[]): SmartDirEntry[] {
  return entries
    .map((entry, index) => ({ entry, index }))
    .sort((a, b) => priorityOf(a.entry.dir) - priorityOf(b.entry.dir) || a.index - b.index)
    .map(({ entry }) => entry)
}
/** 新规则的优先级：排在现有规则后面 */
export function nextPriority(entries: readonly SmartDirEntry[]): number {
  const values = entries.map((e) => priorityOf(e.dir)).filter(Number.isFinite)
  return values.length === 0 ? 1 : Math.floor(Math.max(...values)) + 1
}

// ---- 条件 ----

/** 「添加条件」的顺序；后端认的字段见 /organization/reference 的 legacy_condition_fields */
export const CONDITION_FIELDS: readonly string[] = [
  'genre_ids',
  'original_language',
  'production_countries',
  'origin_country',
  'release_year',
  'title_keyword',
  'tmdb_keyword',
]
const CONDITION_LABELS: Record<string, string> = {
  genre_ids: '类型',
  original_language: '原语言',
  production_countries: '制片地区',
  origin_country: '起源地区',
  release_year: '年份',
  title_keyword: '标题关键词',
  tmdb_keyword: 'TMDB 关键词',
}
export const conditionLabel = (field: string): string => own(CONDITION_LABELS, field) ?? field

export interface ConditionValues {
  include: string[]
  exclude: string[]
}
export interface ConditionDraft extends ConditionValues {
  field: string
}

export function parseCondition(raw: string): ConditionValues {
  const values: ConditionValues = { include: [], exclude: [] }
  for (const part of raw.split(',')) {
    const entry = part.trim()
    if (!entry.startsWith('!')) {
      if (entry) values.include.push(entry)
      continue
    }
    const excluded = entry.slice(1).trim()
    if (excluded) values.exclude.push(excluded)
  }
  return values
}

export function formatCondition(values: ConditionValues): string {
  return [...values.include, ...values.exclude.map((v) => `!${v}`)].join(',')
}
const sameList = (a: readonly string[], b: readonly string[]) =>
  a.length === b.length && a.every((v, i) => v === b[i])
const sameValues = (a: ConditionValues, b: ConditionValues) =>
  sameList(a.include, b.include) && sameList(a.exclude, b.exclude)

/** 条件用哪些 TMDB 字典给选项；返回空表的直接填写 */
export function dictionariesFor(
  field: string,
  media: readonly MediaKind[],
): OrganizationDictionaryName[] {
  if (field === 'genre_ids') return media.map((m) => (m === 'movie' ? 'movie-genres' : 'tv-genres'))
  if (field === 'original_language') return ['languages']
  if (field === 'production_countries' || field === 'origin_country') return ['countries']
  return []
}

// ---- 命名 ----

// 18 个预设（services/media_workflows/library/rename_templates.py 的 PRESETS）：类别、名称、例子
const PRESETS: Record<string, [group: string, name: string, example: string]> = {
  tv_plex: ['剧集', 'Plex', '片名 - S01E01'],
  tv_simple: ['剧集', '简洁', '片名.S01E01'],
  tv_detailed: ['剧集', '详细', '片名.年份.S01E01.画质.HDR.来源.格式.音轨'],
  tv_chinese: ['剧集', '中文', '片名.第1季第1集'],
  movie_imdb: ['电影', '带年份', '片名 (年份)'],
  movie_detailed: ['电影', '详细', '片名.年份.画质.HDR.来源.格式.音轨'],
  movie_simple: ['电影', '简洁', '片名.年份'],
  movie_chinese: ['电影', '中文', '片名.年份年'],
  variety_date: ['综艺', '按日期', '片名.年月日.第1期'],
  variety_simple: ['综艺', '简洁', '片名.第1期'],
  variety_detailed: ['综艺', '详细', '片名.年份.第1期.画质.HDR'],
  anime_simple: ['动漫', '简洁', '片名.第01话'],
  anime_detailed: ['动漫', '详细', '片名.第01话.画质.HDR'],
  doc_simple: ['纪录片', '简洁', '片名'],
  doc_detailed: ['纪录片', '详细', '片名.年份.画质.HDR.来源'],
  numbered: ['其他', '编号', '片名.001'],
  date_format: ['其他', '日期', '片名.年-月-日'],
  group_format: ['其他', '字幕组', '[字幕组]片名.S01E01'],
}
const GROUPS = ['剧集', '电影', '综艺', '动漫', '纪录片', '其他', '自定义模板', '用不了的模板']
/** 没选模板时后端用的命名（organization_settings._legacy_rule 的 default_file） */
const DEFAULT_EXAMPLE: Record<MediaKind, string> = { movie: '片名 (年份)', tv: '片名.S01E01' }

export function templateText(id: string | null, media: MediaKind): string {
  if (id === null) return `默认：${DEFAULT_EXAMPLE[media]}`
  return own(PRESETS, id)?.[2] ?? `自定义模板 ${id}`
}

export interface TemplateOption {
  value: string
  label: string
}
/** 模板下拉的分组：预设按类别，后端列出的其余 ID 是自建模板；选中的模板用不了（删了或不适用于这种媒体）也列出来，免得悄悄换掉 */
export function templateGroups(
  ids: readonly string[],
  current: string | null,
): Array<{ label: string; options: TemplateOption[] }> {
  const groups = new Map<string, TemplateOption[]>()
  const add = (group: string, option: TemplateOption) =>
    groups.set(group, [...(groups.get(group) ?? []), option])
  for (const id of ids) {
    const preset = own(PRESETS, id)
    if (preset) add(preset[0], { value: id, label: `${preset[1]}：${preset[2]}` })
    else add('自定义模板', { value: id, label: id })
  }
  if (current !== null && !ids.includes(current)) {
    add('用不了的模板', { value: current, label: current })
  }
  return GROUPS.filter((g) => groups.has(g)).map((label) => ({
    label,
    options: groups.get(label) ?? [],
  }))
}

// 标题格式的三个预设（organization_settings._TITLE_STYLES）；别的字符串是自定义格式
const TITLE_STYLES: Record<string, string> = {
  simple: '片名',
  with_year: '片名 (年份)',
  with_year_tmdbid: '片名 (年份) [tmdbid=…]',
}
export const TITLE_PRESETS: readonly string[] = Object.keys(TITLE_STYLES)
export const isTitlePreset = (style: string): boolean => hasOwn(TITLE_STYLES, style)
export const titleStyleLabel = (style: string): string => own(TITLE_STYLES, style) ?? style

/** 每种媒体实际用的模板：先看 rename_templates，再看两种共用的 rename_template（同 _legacy_rule） */
export function templatesOf(dir: RawDirectory | null): Record<MediaKind, string | null> {
  const shared = text(dir?.rename_template)
  const perMedia = dir && isRecord(dir.rename_templates) ? dir.rename_templates : {}
  return { movie: text(perMedia.movie) ?? shared, tv: text(perMedia.tv) ?? shared }
}

// ---- 草稿 ----

export interface SmartDirDraft {
  name: string
  path: string
  priority: number | null
  media_types: MediaKind[]
  /** 预设名或自定义格式 */
  title_style: string
  templates: Record<MediaKind, string | null>
  /** GB；空着（或 0）是不限 */
  min_gb: number | null
  max_gb: number | null
  conditions: ConditionDraft[]
}
export function draftOf(entry: SmartDirEntry): SmartDirDraft {
  const d = entry.dir
  const conditions = isRecord(d.conditions) ? d.conditions : {}
  const types = Array.isArray(d.media_types) ? d.media_types : []
  return {
    name: entry.name,
    path: typeof d.path === 'string' ? d.path : '',
    priority: typeof d.priority === 'number' ? d.priority : null,
    media_types: MEDIA_KINDS.filter((m) => types.includes(m)),
    title_style: text(d.title_style) ?? 'simple',
    templates: templatesOf(d),
    min_gb: positive(d.min_file_size_gb),
    max_gb: positive(d.max_file_size_gb),
    conditions: Object.entries(conditions).map(([field, raw]) => ({
      field,
      ...parseCondition(typeof raw === 'string' ? raw : ''),
    })),
  }
}

export function newDraft(entries: readonly SmartDirEntry[]): SmartDirDraft {
  return {
    name: '',
    path: '',
    priority: nextPriority(entries),
    media_types: ['movie', 'tv'],
    title_style: 'simple',
    templates: { movie: null, tv: null },
    min_gb: null,
    max_gb: null,
    conditions: [],
  }
}

/** 条件写回：值没变的字段保留原来的写法（空格、顺序），一个值都没有的字段去掉 */
function conditionsOf(
  draft: SmartDirDraft,
  before: Record<string, unknown>,
): Record<string, string> {
  const out: Record<string, string> = {}
  for (const c of draft.conditions) {
    if (c.include.length === 0 && c.exclude.length === 0) continue
    const raw = before[c.field]
    out[c.field] =
      typeof raw === 'string' && sameValues(parseCondition(raw), c) ? raw : formatCondition(c)
  }
  return out
}

const sameSet = (a: unknown, b: readonly string[]) =>
  Array.isArray(a) && a.length === b.length && b.every((v) => a.includes(v))
/**
 * 草稿 → 要写回的规则。新规则写全字段；已有规则从原样复制起，只改动过的字段。
 * 改模板时把两种媒体的模板都写进 rename_templates 并去掉共用的 rename_template，
 * 否则选「默认」的那种媒体会退回共用模板。
 */
export function directoryOf(draft: SmartDirDraft, original: RawDirectory | null): RawDirectory {
  const media_types = MEDIA_KINDS.filter((m) => draft.media_types.includes(m))
  const path = draft.path.trim()
  const title_style = draft.title_style.trim()
  const min = positive(draft.min_gb)
  const max = positive(draft.max_gb)
  const before = original && isRecord(original.conditions) ? original.conditions : {}
  const conditions = conditionsOf(draft, before)
  if (!original) {
    return {
      media_types,
      path,
      priority: draft.priority,
      conditions,
      title_style,
      rename_templates: { ...draft.templates },
      min_file_size_gb: min,
      max_file_size_gb: max,
    }
  }
  const out: RawDirectory = { ...original }
  if (!sameSet(original.media_types, media_types)) out.media_types = media_types
  if (original.path !== path) out.path = path
  if (original.priority !== draft.priority) out.priority = draft.priority
  if ((text(original.title_style) ?? 'simple') !== title_style) out.title_style = title_style
  const templates = templatesOf(original)
  if (MEDIA_KINDS.some((m) => templates[m] !== draft.templates[m])) {
    out.rename_templates = { ...draft.templates }
    delete out.rename_template
  }
  if (positive(original.min_file_size_gb) !== min) out.min_file_size_gb = min
  if (positive(original.max_file_size_gb) !== max) out.max_file_size_gb = max
  if (JSON.stringify(conditions) !== JSON.stringify(before)) out.conditions = conditions
  return out
}

/** 写回的规则和原来一样（编辑表单没改动时不保存） */
export const sameDirectory = (a: RawDirectory, b: RawDirectory): boolean =>
  JSON.stringify(a) === JSON.stringify(b)
// ---- 校验（范围照后端 LegacyDirectory 和 _legacy_condition_value） ----

export interface ValidationContext {
  /** 别的规则的名称（改名时不能重名） */
  otherNames: readonly string[]
  /** 每种媒体能选的模板 ID（/organization/reference 的 rule_templates） */
  templates: Record<MediaKind, readonly string[]>
}
export type DraftField =
  | 'name'
  | 'path'
  | 'priority'
  | 'media_types'
  | 'title_style'
  | 'templates'
  | 'size'
  | 'conditions'
export type DraftErrors = Partial<Record<DraftField, string>>

const MAX_GB = 2 ** 32
const YEARS = /^(\d{4})(?:-(\d{4}))?$/
const DIGITS = /^\d+$/

function validYears(value: string): boolean {
  const match = YEARS.exec(value)
  if (!match) return false
  const from = Number(match[1])
  const to = Number(match[2] ?? match[1])
  return from >= 1800 && to <= 2200 && from <= to
}

function conditionError(c: ConditionDraft): string | null {
  const values = [...c.include, ...c.exclude]
  const label = conditionLabel(c.field)
  if (values.some((v) => v.startsWith('!'))) return `${label}的值不能以 ! 开头（! 表示排除）`
  if (c.field === 'genre_ids' && !values.every((v) => DIGITS.test(v) && Number(v) > 0)) {
    return '类型要从列表里选（TMDB 的类型 ID）'
  }
  if (c.field === 'tmdb_keyword' && values.some((v) => DIGITS.test(v) && Number(v) === 0)) {
    return 'TMDB 关键词填 ID 时要大于 0'
  }
  if (c.field === 'release_year' && !values.every(validYears)) {
    return '年份写成 2020 或 2000-2010（1800～2200，前小后大）'
  }
  return null
}

const COUNTRY_FIELDS = ['production_countries', 'origin_country']
const LETTERS = /^[A-Za-z]{2}$/

/** 没有字典（或字典没读到）时直接填的一个值：按字段认，不认的写明原因 */
export function parseValue(field: string, entry: string): { value: string } | { error: string } {
  const value = field === 'release_year' ? entry.replace(/\s+/g, '') : entry.trim()
  if (value.startsWith('!')) return { error: '不用写 !，要排除的填在「排除」里' }
  if (field === 'genre_ids') {
    return DIGITS.test(value) && Number(value) > 0
      ? { value: String(Number(value)) }
      : { error: '填 TMDB 的类型 ID（数字），例如 16' }
  }
  if (field === 'release_year') {
    return validYears(value)
      ? { value }
      : { error: '年份写成 2020 或 2000-2010（1800～2200，前小后大）' }
  }
  if (COUNTRY_FIELDS.includes(field)) {
    return LETTERS.test(value)
      ? { value: value.toUpperCase() }
      : { error: '填两个字母的地区代码，例如 JP' }
  }
  if (field === 'original_language') {
    return LETTERS.test(value)
      ? { value: value.toLowerCase() }
      : { error: '填两个字母的语言代码，例如 ja' }
  }
  if (field === 'tmdb_keyword' && DIGITS.test(value) && Number(value) === 0) {
    return { error: 'TMDB 关键词填 ID 时要大于 0' }
  }
  return { value }
}

function sizeError(min: number | null, max: number | null): string | null {
  const bad = (v: number | null) => v !== null && (!Number.isFinite(v) || v < 0 || v > MAX_GB)
  if (bad(min) || bad(max)) return '大小要填不小于 0 的数字'
  if (min !== null && max !== null && min > 0 && max > 0 && min > max) return '最小不能大于最大'
  return null
}
function templateError(draft: SmartDirDraft, ctx: ValidationContext): string | null {
  // 后端只核对选中的媒体用的模板
  for (const media of draft.media_types) {
    const id = draft.templates[media]
    if (id !== null && !ctx.templates[media].includes(id)) {
      return `${MEDIA_LABELS[media]}用不了模板「${id}」，换一个`
    }
  }
  return null
}

export function validateDraft(draft: SmartDirDraft, ctx: ValidationContext): DraftErrors {
  const errors: DraftErrors = {}
  const name = draft.name.trim()
  if (!name) errors.name = '要填名称'
  else if (name.length > 256) errors.name = '名称最多 256 个字'
  else if (ctx.otherNames.includes(name)) errors.name = '已经有同名的规则'
  const path = draft.path.trim()
  if (!path) errors.path = '要填目录'
  else if (path.length > 512) errors.path = '目录最多 512 个字'
  const priority = draft.priority
  if (priority === null || !Number.isFinite(priority) || priority < 1) {
    errors.priority = '优先级要填不小于 1 的数字'
  }
  if (draft.media_types.length === 0) errors.media_types = '电影和剧集至少选一种'
  const style = draft.title_style.trim()
  if (!style) errors.title_style = '要填标题格式'
  else if (style.length > 512) errors.title_style = '标题格式最多 512 个字'
  const template = templateError(draft, ctx)
  if (template) errors.templates = template
  const size = sizeError(draft.min_gb, draft.max_gb)
  if (size) errors.size = size
  const condition = draft.conditions.map(conditionError).find((e) => e !== null)
  if (condition) errors.conditions = condition
  return errors
}

// ---- 列表上的说明 ----

/** 条件值的显示名：字典里找得到用名字，找不到原样 */
export type ValueLabel = (field: string, value: string) => string
const plainValue: ValueLabel = (_field, value) => value

export function conditionSummary(dir: RawDirectory, label: ValueLabel = plainValue): string[] {
  const conditions = isRecord(dir.conditions) ? dir.conditions : {}
  const lines: string[] = []
  for (const [field, raw] of Object.entries(conditions)) {
    const values = parseCondition(typeof raw === 'string' ? raw : '')
    const name = conditionLabel(field)
    const join = (list: string[]) => list.map((v) => label(field, v)).join('、')
    if (values.include.length > 0) lines.push(`${name}：${join(values.include)}`)
    if (values.exclude.length > 0) lines.push(`排除${name}：${join(values.exclude)}`)
  }
  return lines
}

export function sizeText(dir: RawDirectory): string | null {
  const min = positive(dir.min_file_size_gb)
  const max = positive(dir.max_file_size_gb)
  if (min !== null && max !== null) return `${min}–${max} GB`
  if (min !== null) return `${min} GB 以上`
  if (max !== null) return `${max} GB 以下`
  return null
}

// ---- 导入 ----

export interface LegacyDocument {
  version: '1.0'
  exportTime: string
  tmdbDirectoryConfig: Record<string, LegacyDirectoryInput>
}
export type ImportCheck = { document: LegacyDocument; count: number } | { error: string }

/**
 * 读进来的 JSON 是不是 MediaHelp 导出的 TMDB 智能目录。后端的文档模型不收别的字段，这里只留
 * version、exportTime、tmdbDirectoryConfig 三项。原生格式会换掉整个整理配置，之后这张表单
 * 就读不出来了，所以这里不收。
 */
export function legacyDocument(value: unknown): ImportCheck {
  if (isRecord(value) && value.format === 'subnotifyhub_organization') {
    return { error: '这是本程序导出的整理配置，这里只能导入 MediaHelp 的 TMDB 智能目录' }
  }
  if (!isRecord(value) || !isRecord(value.tmdbDirectoryConfig)) {
    return { error: '文件里没有 TMDB 智能目录（tmdbDirectoryConfig）' }
  }
  const config = value.tmdbDirectoryConfig
  const count = Object.keys(config).length
  if (count > MAX_SMART_DIRS) {
    return { error: `一次最多 ${MAX_SMART_DIRS} 条规则，文件里有 ${count} 条` }
  }
  return {
    document: {
      version: '1.0',
      exportTime: typeof value.exportTime === 'string' ? value.exportTime : '',
      tmdbDirectoryConfig: config as Record<string, LegacyDirectoryInput>,
    },
    count,
  }
}
