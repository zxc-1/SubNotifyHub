// features/subscriptions/settings/settingsDraft.ts —— 订阅「设置」页的草稿（设计 6.2「设置」）
// 读写全局配置 GET / PATCH /config。PATCH 是深合并（services/media_workflows/stores/config.py 的 _merge）：
// 字典逐键合并、列表整个替换；subscription_defaults.cleanup 的 accounts、upgrade_accounts 整个替换；
// 默认目录 target 要 binding_id、root_id 成对提交（后端会核验目录）。所以每个字段记下它在配置里的路径，
// 只提交改过的字段；409 以后按路径判断冲突（同任务中心设置 features/tasks/taskSettings.ts）。
// 校验范围照抄后端 SubscriptionDefaults / ValidationBudgetOverride / SubscriptionCleanupConfig，最终以服务端为准。
// 页面上的草稿是响应式代理，子组件发出的新对象里也可能套着代理，structuredClone 克隆不了，
// 所以复制一律走 JSON（取值都是字符串、数字、布尔、null、数组和普通对象）。
import type {
  MediaConfig,
  OrganizationConfig,
  SubscriptionCleanupConfig,
  SubscriptionDefaults,
  SubscriptionQuality,
} from '@/types/media'

export type SourceId = NonNullable<SubscriptionDefaults['search_sources']>[number]
export type SeasonFormat = OrganizationConfig['season_directory_format']
export type YearStrategy = OrganizationConfig['year_strategy']
export type FieldPath = readonly string[]

export type SettingsSection =
  | 'target'
  | 'schedule'
  | 'search'
  | 'files'
  | 'quality'
  | 'space'
  | 'organize'
  | 'cleanup'
  | 'other'

export interface SettingsDraft {
  target: { binding_id: string; root_id: string } | null
  cron: string
  timezone: string
  /** null：按全局（全局开着的来源都用） */
  search_sources: SourceId[] | null
  search_keywords: string[]
  /** 覆盖全局 search.validation；空着按全局 */
  validation: {
    max_attempted: number | null
    max_valid_discovered: number | null
    interval_seconds: number | null
  }
  enable_rapid: boolean
  /** null：所有网盘的分享都收 */
  source_providers: string[] | null
  /** extensions 为 null 是不限格式，空表是一种都不收 */
  files: { extensions: string[] | null; min_bytes: number | null; max_bytes: number | null }
  quality: SubscriptionQuality
  space: { enabled: boolean; min_free_bytes: number }
  season_directory_format: SeasonFormat
  year_strategy: YearStrategy
  cleanup: Required<Omit<SubscriptionCleanupConfig, 'inactive_days'>> & {
    inactive_days: number | null
  }
}

/** 后端的默认值（config.py）；「恢复默认」用它，后端没有单独的重置接口 */
export const DEFAULT_CRON = '0 */6 * * *'
export const DEFAULT_TIMEZONE = 'Asia/Shanghai'

export function defaultDraft(): SettingsDraft {
  return {
    target: null,
    cron: DEFAULT_CRON,
    timezone: DEFAULT_TIMEZONE,
    search_sources: null,
    search_keywords: [],
    validation: { max_attempted: null, max_valid_discovered: null, interval_seconds: null },
    enable_rapid: false,
    source_providers: null,
    files: { extensions: null, min_bytes: null, max_bytes: null },
    quality: {
      min_resolution: null,
      excluded_keywords: [],
      preferred_hdr: [],
      preferred_video_codecs: [],
      legacy_scoring: null,
    },
    space: { enabled: false, min_free_bytes: 0 },
    season_directory_format: 'season_padded',
    year_strategy: 'first_air_date',
    cleanup: {
      archive_cloud: false,
      archive_strm: false,
      mode: 'global',
      accounts: {},
      upgrade_cloud: false,
      upgrade_strm: false,
      upgrade_accounts: {},
      inactive_days: null,
    },
  }
}

function copy<T>(value: T): T {
  return value === undefined ? value : (JSON.parse(JSON.stringify(value)) as T)
}

/** 草稿的一份拷贝（撤销修改时用底稿换回草稿） */
export function copyDraft(draft: SettingsDraft): SettingsDraft {
  return copy(draft)
}

export function draftFromConfig(config: MediaConfig): SettingsDraft {
  const base = defaultDraft()
  const defaults = config.subscription_defaults ?? ({} as Partial<SubscriptionDefaults>)
  const budget = defaults.validation_budget ?? {}
  const files = defaults.file_filter ?? {}
  const space = defaults.space_guard
  const cleanup = defaults.cleanup
  const organization = config.organization
  const draft: SettingsDraft = {
    target: defaults.target
      ? { binding_id: defaults.target.binding_id, root_id: defaults.target.root_id }
      : null,
    cron: config.cron ?? base.cron,
    timezone: config.timezone ?? base.timezone,
    search_sources: defaults.search_sources ?? null,
    search_keywords: defaults.search_keywords ?? [],
    validation: {
      max_attempted: budget.max_attempted ?? null,
      max_valid_discovered: budget.max_valid_discovered ?? null,
      interval_seconds: budget.interval_seconds ?? null,
    },
    enable_rapid: defaults.enable_rapid ?? false,
    source_providers: defaults.source_providers ?? null,
    files: {
      extensions: files.extensions ?? null,
      min_bytes: files.min_bytes ?? null,
      max_bytes: files.max_bytes ?? null,
    },
    quality: { ...base.quality, ...(defaults.quality ?? {}) },
    space: space ? { enabled: space.enabled, min_free_bytes: space.min_free_bytes } : base.space,
    season_directory_format: organization?.season_directory_format ?? base.season_directory_format,
    year_strategy: organization?.year_strategy ?? base.year_strategy,
    cleanup: cleanup
      ? {
          archive_cloud: cleanup.archive_cloud,
          archive_strm: cleanup.archive_strm,
          mode: cleanup.mode,
          accounts: cleanup.accounts ?? {},
          upgrade_cloud: cleanup.upgrade_cloud,
          upgrade_strm: cleanup.upgrade_strm,
          upgrade_accounts: cleanup.upgrade_accounts ?? {},
          inactive_days: cleanup.inactive_days ?? null,
        }
      : base.cleanup,
  }
  return copy(draft)
}

// ---- 字段和它在配置里的路径 ----

interface Field {
  path: FieldPath
  get: (d: SettingsDraft) => unknown
  set: (d: SettingsDraft, value: unknown) => void
}

const SD = 'subscription_defaults'

function field<T>(
  path: FieldPath,
  get: (d: SettingsDraft) => T,
  set: (d: SettingsDraft, value: T) => void,
): Field {
  return { path, get, set: set as Field['set'] }
}

const FIELDS: readonly Field[] = [
  field(
    ['cron'],
    (d) => d.cron,
    (d, v: string) => void (d.cron = v),
  ),
  field(
    ['timezone'],
    (d) => d.timezone,
    (d, v: string) => void (d.timezone = v),
  ),
  field(
    [SD, 'target'],
    (d) => d.target,
    (d, v: SettingsDraft['target']) => void (d.target = v),
  ),
  field(
    [SD, 'search_sources'],
    (d) => d.search_sources,
    (d, v: SettingsDraft['search_sources']) => void (d.search_sources = v),
  ),
  field(
    [SD, 'search_keywords'],
    (d) => d.search_keywords,
    (d, v: string[]) => void (d.search_keywords = v),
  ),
  ...(['max_attempted', 'max_valid_discovered', 'interval_seconds'] as const).map((key) =>
    field(
      [SD, 'validation_budget', key],
      (d) => d.validation[key],
      (d, v: number | null) => void (d.validation[key] = v),
    ),
  ),
  field(
    [SD, 'enable_rapid'],
    (d) => d.enable_rapid,
    (d, v: boolean) => void (d.enable_rapid = v),
  ),
  field(
    [SD, 'source_providers'],
    (d) => d.source_providers,
    (d, v: string[] | null) => void (d.source_providers = v),
  ),
  field(
    [SD, 'file_filter', 'extensions'],
    (d) => d.files.extensions,
    (d, v: string[] | null) => void (d.files.extensions = v),
  ),
  ...(['min_bytes', 'max_bytes'] as const).map((key) =>
    field(
      [SD, 'file_filter', key],
      (d) => d.files[key],
      (d, v: number | null) => void (d.files[key] = v),
    ),
  ),
  ...(
    [
      'min_resolution',
      'excluded_keywords',
      'preferred_hdr',
      'preferred_video_codecs',
      'legacy_scoring',
    ] as const
  ).map((key) =>
    field(
      [SD, 'quality', key],
      (d) => d.quality[key],
      (d, v: unknown) => void ((d.quality as Record<string, unknown>)[key] = v),
    ),
  ),
  field(
    [SD, 'space_guard', 'enabled'],
    (d) => d.space.enabled,
    (d, v: boolean) => void (d.space.enabled = v),
  ),
  field(
    [SD, 'space_guard', 'min_free_bytes'],
    (d) => d.space.min_free_bytes,
    (d, v: number) => void (d.space.min_free_bytes = v),
  ),
  field(
    ['organization', 'season_directory_format'],
    (d) => d.season_directory_format,
    (d, v: SeasonFormat) => void (d.season_directory_format = v),
  ),
  field(
    ['organization', 'year_strategy'],
    (d) => d.year_strategy,
    (d, v: YearStrategy) => void (d.year_strategy = v),
  ),
  ...(
    [
      'archive_cloud',
      'archive_strm',
      'mode',
      'accounts',
      'upgrade_cloud',
      'upgrade_strm',
      'upgrade_accounts',
      'inactive_days',
    ] as const
  ).map((key) =>
    field(
      [SD, 'cleanup', key],
      (d) => d.cleanup[key],
      (d, v: unknown) => void ((d.cleanup as Record<string, unknown>)[key] = v),
    ),
  ),
]

const keyOf = (path: FieldPath) => path.join('.')
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

/** 草稿和底稿不同的字段 */
export function changedPaths(base: SettingsDraft, draft: SettingsDraft): FieldPath[] {
  return FIELDS.filter((f) => !same(f.get(base), f.get(draft))).map((f) => f.path)
}

/** 只含改过字段的嵌套补丁，直接作为 PATCH /config 的 patch */
export function buildPatch(base: SettingsDraft, draft: SettingsDraft): Record<string, unknown> {
  const patch: Record<string, unknown> = {}
  for (const f of FIELDS) {
    const value = f.get(draft)
    if (same(f.get(base), value)) continue
    let node = patch
    for (const part of f.path.slice(0, -1)) {
      node[part] ??= {}
      node = node[part] as Record<string, unknown>
    }
    node[f.path[f.path.length - 1]] = copy(value)
  }
  return patch
}

/** 409 以后：自己改过、服务端也改了（和底稿不同）的字段才算冲突 */
export function conflictingPaths(
  base: SettingsDraft,
  latest: SettingsDraft,
  dirty: readonly FieldPath[],
): FieldPath[] {
  const wanted = new Set(dirty.map(keyOf))
  return FIELDS.filter((f) => wanted.has(keyOf(f.path)) && !same(f.get(base), f.get(latest))).map(
    (f) => f.path,
  )
}

/** 以 target 为底稿，把 source 里 paths 这些字段的值搬过去（409 后换到服务端新版本时用） */
export function withChanges(
  target: SettingsDraft,
  source: SettingsDraft,
  paths: readonly FieldPath[],
): SettingsDraft {
  const next = copy(target)
  const wanted = new Set(paths.map(keyOf))
  for (const f of FIELDS) {
    if (wanted.has(keyOf(f.path))) f.set(next, copy(f.get(source)))
  }
  return next
}

// ---- 分区、字段名 ----

const SECTION_BY_FIELD: Record<string, SettingsSection> = {
  target: 'target',
  search_sources: 'search',
  search_keywords: 'search',
  validation_budget: 'search',
  enable_rapid: 'search',
  source_providers: 'search',
  file_filter: 'files',
  quality: 'quality',
  space_guard: 'space',
  cleanup: 'cleanup',
}

/** 后端 422 的字段路径（describeMediaError 的 fields）在哪个分区 */
export function sectionOfPath(path: string): SettingsSection {
  const [top, second, third] = path.split('.')
  if (top === 'cron' || top === 'timezone') return 'schedule'
  if (top === 'organization') return 'organize'
  if (top !== SD) return 'other'
  // 「自动替换低质量版本」放在质量分区（设计 6.2）
  if (second === 'cleanup' && third?.startsWith('upgrade_')) return 'quality'
  return SECTION_BY_FIELD[second ?? ''] ?? 'other'
}

const LABELS: Record<string, string> = {
  cron: '默认定时',
  timezone: '时区',
  [`${SD}.target`]: '默认账号和目录',
  [`${SD}.search_sources`]: '搜索来源',
  [`${SD}.search_keywords`]: '搜索关键词',
  [`${SD}.validation_budget.max_attempted`]: '最多尝试',
  [`${SD}.validation_budget.max_valid_discovered`]: '找到几个有效就停',
  [`${SD}.validation_budget.interval_seconds`]: '验链间隔',
  [`${SD}.enable_rapid`]: '秒传',
  [`${SD}.source_providers`]: '收哪些网盘的分享',
  [`${SD}.file_filter.extensions`]: '文件格式',
  [`${SD}.file_filter.min_bytes`]: '最小文件',
  [`${SD}.file_filter.max_bytes`]: '最大文件',
  [`${SD}.quality.min_resolution`]: '最低分辨率',
  [`${SD}.quality.excluded_keywords`]: '质量排除项',
  [`${SD}.quality.preferred_hdr`]: 'HDR 偏好',
  [`${SD}.quality.preferred_video_codecs`]: '编码偏好',
  [`${SD}.quality.legacy_scoring`]: '质量优先顺序和评分',
  [`${SD}.space_guard.enabled`]: '剩余空间检查',
  [`${SD}.space_guard.min_free_bytes`]: '最小剩余空间',
  'organization.season_directory_format': '季目录格式',
  'organization.year_strategy': '剧集年份',
  [`${SD}.cleanup.archive_cloud`]: '归档时删网盘文件',
  [`${SD}.cleanup.archive_strm`]: '归档时删 STRM',
  [`${SD}.cleanup.mode`]: '归档清理按全局还是按账号',
  [`${SD}.cleanup.accounts`]: '按账号的归档清理',
  [`${SD}.cleanup.upgrade_cloud`]: '换更好版本时删旧的网盘文件',
  [`${SD}.cleanup.upgrade_strm`]: '换更好版本时删旧的 STRM',
  [`${SD}.cleanup.upgrade_accounts`]: '按账号换更好的版本',
  [`${SD}.cleanup.inactive_days`]: '多久没新文件自动归档',
}

/** 比字段更深的路径（例如列表里的某一项）用字段的名字；认不出的原样显示 */
export function fieldLabel(path: FieldPath): string {
  for (let n = path.length; n > 0; n--) {
    const label = LABELS[keyOf(path.slice(0, n))]
    if (label) return label
  }
  return keyOf(path)
}

// ---- 校验 ----

function validTimeZone(zone: string): boolean {
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: zone })
    return zone.trim() !== ''
  } catch {
    return false
  }
}

const positiveOrNull = (v: number | null) => v === null || (Number.isInteger(v) && v > 0)

/** 后端 SearchKeywords：最多 5 个，每个 1～100 字（去掉两头空格以后） */
export const MAX_SEARCH_KEYWORDS = 5
const MAX_KEYWORD_LENGTH = 100

/** 提交前在前端能查出来的；其余交给后端（422 的字段对到分区，见 sectionOfPath） */
export function validateSettings(d: SettingsDraft): Partial<Record<SettingsSection, string>> {
  const errors: Partial<Record<SettingsSection, string>> = {}
  if (d.target && (!d.target.binding_id.trim() || !d.target.root_id.trim())) {
    errors.target = '默认目录要同时选账号和目录'
  }
  if (!d.cron.trim() || !validTimeZone(d.timezone)) {
    errors.schedule = '定时要填 Cron 表达式；时区要用 IANA 名字，例如 Asia/Shanghai'
  }
  const {
    max_attempted: attempted,
    max_valid_discovered: valid,
    interval_seconds: gap,
  } = d.validation
  const search: string[] = []
  if (
    !positiveOrNull(attempted) ||
    !positiveOrNull(valid) ||
    (gap !== null && !(Number.isFinite(gap) && gap >= 0))
  ) {
    search.push('验链次数要填正整数，间隔要填不小于 0 的秒数（空着按全局）')
  }
  const words = d.search_keywords
  if (words.length > MAX_SEARCH_KEYWORDS || words.some((w) => w.length > MAX_KEYWORD_LENGTH)) {
    search.push(`搜索关键词最多 ${MAX_SEARCH_KEYWORDS} 个，每个不超过 ${MAX_KEYWORD_LENGTH} 字`)
  }
  if (search.length > 0) errors.search = search.join('；')
  const { min_bytes: min, max_bytes: max } = d.files
  if (min !== null && max !== null && min > max) errors.files = '最小文件不能比最大文件还大'
  if (!(d.space.min_free_bytes >= 0)) errors.space = '最小剩余空间不能是负数'
  const days = d.cleanup.inactive_days
  if (days !== null && !(Number.isInteger(days) && days >= 1 && days <= 3650)) {
    errors.cleanup = '自动归档的天数填 1～3650（空着是不自动归档）'
  }
  return errors
}
