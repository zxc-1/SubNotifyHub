// features/subscriptions/subscriptionForm.ts —— 新建、编辑订阅的表单模型（设计 6.2 第 3 步、4.6）
//
// 策略按分组选「跟随默认」或「自定义」（来源多一个「不搜索」，开关类的「自定义 / 关」就是开和关）。
// 分组和后端可继承的路径对应（application/usecases/media_workflows/subscriptions.py 的 _INHERITABLE_POLICY_FIELDS）：
//   质量 quality；文件 file_filter.*；来源 search_sources；关键词 search_keywords；秒传 enable_rapid；
//   验链 validation_budget.*；空间 space_guard.*；完成后 postprocess.*。
// 后端只能整组切回默认（发 null），带点的子字段不能单独切回，所以这几组都按整组处理：
// 新建时跟随默认的不发、自定义的发整组；编辑时只发改了的分组，切回默认发 null，自定义发整组。
// 不可继承的（生成 STRM、继续追更、追齐后暂停、整理）直接发值。
import { codeTitle } from '@/api/media/errors'
import { bytesLabel } from '@/features/media/byteSize'
import type { ToggleItem } from '@/features/media/components/OrderedToggleList.vue'
import type { TriValue } from '@/features/media/components/TriState.vue'
import type {
  PolicyChanges,
  FeatureView,
  StrmProfileView,
  SubscriptionCreateBody,
  SubscriptionDefaultsView,
  SubscriptionPatch,
  SubscriptionPolicy,
  SubscriptionQuality,
  SubscriptionView,
} from '@/types/media'
import type { Selection } from './selection'
import { searchSourceLabel } from './subscriptionView'

export interface SourceOption {
  id: string
  available: boolean
  reason: string | null
}

export interface FormContext {
  defaults: SubscriptionDefaultsView
  /** 能力表里的搜索来源（不含自选链接），顺序同后端 */
  sources: SourceOption[]
}

export interface DirValue {
  binding_id: string
  root_id: string
}

export interface FormDraft {
  display_name: string
  target: DirValue | null
  generate_strm: boolean
  strm_profile_id: string | null
  schedule: { enabled: boolean; cron: string; timezone: string }
  continue_ongoing: boolean
  pause_when_complete: boolean
  /** null：按 TMDB 智能目录规则 */
  organize: boolean | null
  quality: { mode: TriValue; value: SubscriptionQuality }
  files: {
    mode: TriValue
    extensions: string[] | null
    min_bytes: number | null
    max_bytes: number | null
  }
  /** off：不搜索（[]） */
  sources: { mode: TriValue; items: ToggleItem[] }
  keywords: { mode: TriValue; value: string[] }
  /** custom：开；off：关 */
  rapid: TriValue
  validation: {
    mode: TriValue
    max_attempted: number | null
    max_valid_discovered: number | null
    interval_seconds: number | null
  }
  space: { mode: TriValue; enabled: boolean; min_free_bytes: number }
  postprocess: { mode: TriValue; emby_refresh: boolean; notify: boolean }
}

export type SectionKey =
  | 'name'
  | 'target'
  | 'strm'
  | 'schedule'
  | 'follow'
  | 'selection'
  | 'quality'
  | 'files'
  | 'sources'
  | 'keywords'
  | 'rapid'
  | 'validation'
  | 'space'
  | 'postprocess'
  | 'other'

const GROUP_PATHS = {
  quality: ['quality'],
  files: ['file_filter.extensions', 'file_filter.min_bytes', 'file_filter.max_bytes'],
  sources: ['search_sources'],
  keywords: ['search_keywords'],
  rapid: ['enable_rapid'],
  validation: [
    'validation_budget.max_attempted',
    'validation_budget.max_valid_discovered',
    'validation_budget.interval_seconds',
  ],
  space: ['space_guard.enabled', 'space_guard.min_free_bytes'],
  postprocess: ['postprocess.emby_refresh', 'postprocess.notify'],
} as const

type GroupKey = keyof typeof GROUP_PATHS
const GROUP_KEYS = Object.keys(GROUP_PATHS) as GroupKey[]

const EMPTY_QUALITY: SubscriptionQuality = {
  min_resolution: null,
  excluded_keywords: [],
  preferred_hdr: [],
  preferred_video_codecs: [],
  legacy_scoring: null,
}

/** 编辑器里的值：自定义时显示、保存的那一份；跟随默认时显示默认值（切到自定义就从它改起） */
function editorValues(policy: SubscriptionPolicy, ctx: FormContext) {
  return {
    // JSON 复制：订阅来自 store，是响应式代理，structuredClone 复制不了
    quality: JSON.parse(JSON.stringify(policy.quality ?? EMPTY_QUALITY)) as SubscriptionQuality,
    files: {
      extensions: policy.file_filter?.extensions ?? null,
      min_bytes: policy.file_filter?.min_bytes ?? null,
      max_bytes: policy.file_filter?.max_bytes ?? null,
    },
    sources: sourceItems(policy.search_sources ?? null, ctx.sources),
    keywords: [...(policy.search_keywords ?? [])],
    validation: {
      max_attempted: policy.validation_budget?.max_attempted ?? null,
      max_valid_discovered: policy.validation_budget?.max_valid_discovered ?? null,
      interval_seconds: policy.validation_budget?.interval_seconds ?? null,
    },
    space: {
      enabled: policy.space_guard?.enabled ?? false,
      min_free_bytes: policy.space_guard?.min_free_bytes ?? 0,
    },
    postprocess: {
      emby_refresh: policy.postprocess?.emby_refresh ?? true,
      notify: policy.postprocess?.notify ?? false,
    },
  }
}

/** 来源顺序：给了顺序的按它排、打开，没列到的关着放后面；没给（跟随全局）时按能力表的顺序，可用的打开 */
export function sourceItems(
  order: readonly string[] | null,
  sources: SourceOption[],
): ToggleItem[] {
  const hint = (s: SourceOption) =>
    s.available ? null : `全局停用：${(s.reason && codeTitle(s.reason)) ?? s.reason ?? '不可用'}`
  const item = (s: SourceOption, enabled: boolean): ToggleItem => ({
    id: s.id,
    label: searchSourceLabel(s.id),
    enabled,
    hint: hint(s),
  })
  if (order === null) return sources.map((s) => item(s, s.available))
  const byId = new Map(sources.map((s) => [s.id, s]))
  const listed = order
    .filter((id) => id !== 'manual')
    .map((id) => byId.get(id) ?? { id, available: false, reason: null })
  const rest = sources.filter((s) => !order.includes(s.id))
  return [...listed.map((s) => item(s, true)), ...rest.map((s) => item(s, false))]
}

/** 能力表的搜索来源（search_sources），去掉自选链接：它不参与排序，有自选链接时后端总把它放第一 */
export function sourceOptions(raw: Record<string, FeatureView> | undefined): SourceOption[] {
  return Object.entries(raw ?? {})
    .filter(([id]) => id !== 'manual')
    .map(([id, f]) => ({ id, available: f.available, reason: f.reason ?? null }))
}

/** 「常用」后缀：高码率片源常见的几种 */
export const COMMON_EXTENSIONS: readonly string[] = ['.mkv', '.mp4', '.ts', '.m2ts', '.iso']

export type PolicyGroup = GroupKey

/** 跟随默认时写一句默认是什么；policy 是 /subscription-defaults 给的生效默认值 */
export function defaultSummary(
  group: PolicyGroup,
  policy: SubscriptionPolicy,
  sources: SourceOption[],
): string {
  switch (group) {
    case 'quality': {
      const q = policy.quality ?? EMPTY_QUALITY
      return `最低 ${q.min_resolution ?? '不限'}，排除 ${(q.excluded_keywords ?? []).length} 项`
    }
    case 'files': {
      const f = policy.file_filter
      const parts = [
        f?.extensions ? `${f.extensions.length} 种格式` : null,
        typeof f?.min_bytes === 'number' ? `至少 ${bytesLabel(f.min_bytes)}` : null,
        typeof f?.max_bytes === 'number' ? `至多 ${bytesLabel(f.max_bytes)}` : null,
      ].filter(Boolean)
      return parts.length > 0 ? parts.join('，') : '格式和大小都不限'
    }
    case 'sources': {
      const order = policy.search_sources ?? null
      if (order !== null && order.length === 0) return '不搜索'
      const names = sourceItems(order, sources)
        .filter((i) => i.enabled)
        .map((i) => i.label)
        .join('、')
      return order === null ? `按全局：${names || '没有可用的来源'}` : names
    }
    case 'keywords': {
      const words = policy.search_keywords ?? []
      return words.length > 0 ? words.join('、') : '没有额外搜索词'
    }
    case 'rapid':
      return policy.enable_rapid ? '开' : '关'
    case 'validation': {
      const v = policy.validation_budget
      if (!v || Object.values(v).every((x) => x === null || x === undefined)) return '按全局'
      const part = (value: number | null | undefined, text: (n: number) => string, name: string) =>
        typeof value === 'number' ? text(value) : `${name}按全局`
      return [
        part(v.max_attempted, (n) => `最多试 ${n} 个`, '尝试数'),
        part(v.max_valid_discovered, (n) => `找到 ${n} 个有效就停`, '有效数'),
        part(v.interval_seconds, (n) => `间隔 ${n} 秒`, '间隔'),
      ].join('，')
    }
    case 'space': {
      const s = policy.space_guard
      return s?.enabled
        ? `剩余不到 ${bytesLabel(s.min_free_bytes ?? 0)} 时不转存`
        : '不检查剩余空间'
    }
    case 'postprocess': {
      const p = policy.postprocess
      return `${p?.emby_refresh ? '刷新 Emby' : '不刷新 Emby'}，${p?.notify ? '发通知' : '不发通知'}`
    }
  }
}

export function draftFromDefaults(ctx: FormContext): FormDraft {
  const policy = ctx.defaults.policy
  const values = editorValues(policy, ctx)
  return {
    display_name: '',
    target: ctx.defaults.target ? { ...ctx.defaults.target } : null,
    generate_strm: policy.generate_strm ?? false,
    strm_profile_id: null,
    schedule: {
      enabled: ctx.defaults.schedule.enabled ?? false,
      cron: ctx.defaults.schedule.cron ?? '0 */6 * * *',
      timezone: ctx.defaults.schedule.timezone ?? 'Asia/Shanghai',
    },
    continue_ongoing: policy.continue_ongoing ?? true,
    pause_when_complete: policy.pause_when_complete ?? true,
    organize: policy.organize ?? null,
    quality: { mode: 'default', value: values.quality },
    files: { mode: 'default', ...values.files },
    sources: { mode: 'default', items: values.sources },
    keywords: { mode: 'default', value: values.keywords },
    rapid: 'default',
    validation: { mode: 'default', ...values.validation },
    space: { mode: 'default', ...values.space },
    postprocess: { mode: 'default', ...values.postprocess },
  }
}

/** 订阅详情里的 policy 是生效值；分组的路径都在 inherit_defaults 里才算跟随默认 */
export function draftFromSubscription(sub: SubscriptionView, ctx: FormContext): FormDraft {
  const policy = sub.policy as unknown as SubscriptionPolicy
  const inherited = new Set(policy.inherit_defaults ?? [])
  const follows = (paths: readonly string[]) => paths.every((p) => inherited.has(p))
  const mode = (paths: readonly string[]): TriValue => (follows(paths) ? 'default' : 'custom')
  const values = editorValues(policy, ctx)
  const schedule = sub.schedule as { enabled?: boolean; cron?: string; timezone?: string }
  const target = sub.target as { binding_id?: unknown; root_id?: unknown }
  const sourcesMode: TriValue = follows(GROUP_PATHS.sources)
    ? 'default'
    : (policy.search_sources ?? []).length === 0
      ? 'off'
      : 'custom'
  const rapid: TriValue = follows(GROUP_PATHS.rapid)
    ? 'default'
    : policy.enable_rapid
      ? 'custom'
      : 'off'
  return {
    display_name: sub.display_name ?? '',
    target:
      typeof target.binding_id === 'string' && typeof target.root_id === 'string'
        ? { binding_id: target.binding_id, root_id: target.root_id }
        : null,
    generate_strm: policy.generate_strm ?? false,
    strm_profile_id: sub.strm_profile_id,
    schedule: {
      enabled: schedule.enabled === true,
      cron: schedule.cron ?? ctx.defaults.schedule.cron ?? '0 */6 * * *',
      timezone: schedule.timezone ?? ctx.defaults.schedule.timezone ?? 'Asia/Shanghai',
    },
    continue_ongoing: policy.continue_ongoing ?? true,
    pause_when_complete: policy.pause_when_complete ?? true,
    organize: policy.organize ?? null,
    quality: { mode: mode(GROUP_PATHS.quality), value: values.quality },
    files: { mode: mode(GROUP_PATHS.files), ...values.files },
    sources: { mode: sourcesMode, items: values.sources },
    keywords: { mode: mode(GROUP_PATHS.keywords), value: values.keywords },
    rapid,
    validation: { mode: mode(GROUP_PATHS.validation), ...values.validation },
    space: { mode: mode(GROUP_PATHS.space), ...values.space },
    postprocess: { mode: mode(GROUP_PATHS.postprocess), ...values.postprocess },
  }
}

/** 一个分组要发的 policy 字段：跟随默认是 null，其余是整组的值 */
function groupPolicy(draft: FormDraft, group: GroupKey): PolicyChanges {
  switch (group) {
    case 'quality':
      return { quality: draft.quality.mode === 'default' ? null : draft.quality.value }
    case 'files': {
      const { mode, ...value } = draft.files
      return { file_filter: mode === 'default' ? null : value }
    }
    case 'sources': {
      const { mode, items } = draft.sources
      const value =
        mode === 'default'
          ? null
          : mode === 'off'
            ? []
            : items.filter((i) => i.enabled).map((i) => i.id)
      return { search_sources: value }
    }
    case 'keywords':
      return { search_keywords: draft.keywords.mode === 'default' ? null : draft.keywords.value }
    case 'rapid':
      return { enable_rapid: draft.rapid === 'default' ? null : draft.rapid === 'custom' }
    case 'validation': {
      const { mode, ...value } = draft.validation
      return { validation_budget: mode === 'default' ? null : value }
    }
    case 'space': {
      const { mode, ...value } = draft.space
      return { space_guard: mode === 'default' ? null : value }
    }
    case 'postprocess': {
      const { mode, ...value } = draft.postprocess
      return { postprocess: mode === 'default' ? null : value }
    }
  }
}

function fixedPolicy(draft: FormDraft): PolicyChanges {
  return {
    generate_strm: draft.generate_strm,
    continue_ongoing: draft.continue_ongoing,
    pause_when_complete: draft.pause_when_complete,
    organize: draft.organize,
  }
}

function groupIsDefault(draft: FormDraft, group: GroupKey): boolean {
  return group === 'rapid' ? draft.rapid === 'default' : draft[group].mode === 'default'
}

export function createBody(
  draft: FormDraft,
  work: Pick<SubscriptionCreateBody, 'media_type' | 'tmdb_id' | 'title'>,
  selection: Selection,
  options: { active: boolean; run_immediately: boolean },
): SubscriptionCreateBody {
  const policy: PolicyChanges = fixedPolicy(draft)
  for (const group of GROUP_KEYS) {
    if (!groupIsDefault(draft, group)) Object.assign(policy, groupPolicy(draft, group))
  }
  const name = draft.display_name.trim()
  return {
    media_type: work.media_type,
    tmdb_id: work.tmdb_id,
    title: work.title,
    ...(name ? { display_name: name } : {}),
    ...(draft.target ? { target: { ...draft.target } } : {}),
    selection: { ...selection },
    schedule: { ...draft.schedule },
    lifecycle: options.active ? 'active' : 'paused',
    run_immediately: options.active && options.run_immediately,
    strm_profile_id: draft.generate_strm ? draft.strm_profile_id : null,
    policy,
  }
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

/** 编辑：和打开时的草稿比，只发改了的；什么都没改返回 null */
export function patchBody(
  draft: FormDraft,
  base: FormDraft,
  selections?: { selection: Selection; baseSelection: Selection },
): Omit<SubscriptionPatch, 'expected_revision'> | null {
  const patch: Omit<SubscriptionPatch, 'expected_revision'> = {}
  const name = draft.display_name.trim()
  if (name !== base.display_name.trim()) patch.display_name = name || null
  if (!same(draft.target, base.target) && draft.target) patch.target = { ...draft.target }
  if (!same(draft.schedule, base.schedule)) patch.schedule = { ...draft.schedule }
  if (selections && !same(selections.selection, selections.baseSelection)) {
    patch.selection = { ...selections.selection }
  }
  // 关掉 STRM 时配置留着（后端只在生成 STRM 时检查），再打开不用重选
  if (draft.strm_profile_id !== base.strm_profile_id) patch.strm_profile_id = draft.strm_profile_id
  const policy: PolicyChanges = {}
  const fixedNow = fixedPolicy(draft)
  const fixedBase = fixedPolicy(base)
  for (const key of Object.keys(fixedNow) as Array<keyof PolicyChanges>) {
    if (!same(fixedNow[key], fixedBase[key])) Object.assign(policy, { [key]: fixedNow[key] })
  }
  for (const group of GROUP_KEYS) {
    // 跟随默认时整组是 null，所以模式变了或自定义的值变了都会不一样
    const now = groupPolicy(draft, group)
    if (!same(now, groupPolicy(base, group))) Object.assign(policy, now)
  }
  if (Object.keys(policy).length > 0) patch.policy = policy
  return Object.keys(patch).length > 0 ? patch : null
}

export type DraftErrors = Partial<Record<SectionKey, string>>

/** 这个账号能用的 STRM 配置：同一个账号、启用、没归档（后端 _valid_profile 的条件） */
export function usableProfiles(profiles: StrmProfileView[], bindingId: string): StrmProfileView[] {
  return profiles.filter((p) => p.binding_id === bindingId && p.enabled && p.archived_at === null)
}

/** 提交前在前端能查出来的；其余交给后端（422 的字段对到分区，见 errorSections） */
export function validateDraft(draft: FormDraft, profiles: StrmProfileView[]): DraftErrors {
  const errors: DraftErrors = {}
  if (!draft.target) errors.target = '先选存到哪个网盘目录'
  if (draft.generate_strm && draft.target) {
    const usable = usableProfiles(profiles, draft.target.binding_id)
    if (usable.length === 0) {
      errors.strm = '这个账号还没有可用的 STRM 配置：先到 STRM 页面建一个，或者关掉「生成 STRM」'
    } else if (!usable.some((p) => p.profile_id === draft.strm_profile_id)) {
      errors.strm = '要生成 STRM 就得选一个 STRM 配置'
    }
  }
  const { mode: filesMode, min_bytes: min, max_bytes: max } = draft.files
  if (filesMode !== 'default' && min !== null && max !== null && min > max) {
    errors.files = '最小文件不能比最大文件还大'
  }
  if (draft.sources.mode === 'custom' && !draft.sources.items.some((i) => i.enabled)) {
    errors.sources = '自定义时至少打开一个来源；不想搜索就选「不搜索」'
  }
  if (draft.validation.mode !== 'default') {
    const {
      max_attempted: attempted,
      max_valid_discovered: valid,
      interval_seconds: gap,
    } = draft.validation
    const positive = (v: number | null) => v === null || (Number.isInteger(v) && v > 0)
    if (!positive(attempted) || !positive(valid) || (gap !== null && !(gap >= 0))) {
      errors.validation = '次数要填正整数，间隔要填不小于 0 的秒数（空着按全局）'
    }
  }
  return errors
}

const POLICY_SECTIONS: Record<string, SectionKey> = {
  quality: 'quality',
  file_filter: 'files',
  search_sources: 'sources',
  search_keywords: 'keywords',
  enable_rapid: 'rapid',
  validation_budget: 'validation',
  space_guard: 'space',
  postprocess: 'postprocess',
  generate_strm: 'strm',
  continue_ongoing: 'follow',
  pause_when_complete: 'follow',
  organize: 'follow',
}
const TOP_SECTIONS: Record<string, SectionKey> = {
  display_name: 'name',
  target: 'target',
  strm_profile_id: 'strm',
  schedule: 'schedule',
  selection: 'selection',
}

/** 后端 422 的一个字段路径（describeMediaError 的 fields）在表单的哪个分区 */
export function sectionOf(path: string): SectionKey {
  const [top, second] = path.split('.')
  if (top === 'policy') return POLICY_SECTIONS[second ?? ''] ?? 'other'
  return TOP_SECTIONS[top] ?? 'other'
}

/** 分区的名字（版本冲突时列出别处改了哪些），顺序同编辑页从上到下 */
export const SECTION_LABELS: Record<SectionKey, string> = {
  name: '显示名称',
  selection: '选集',
  target: '存到哪',
  strm: 'STRM',
  schedule: '定时运行',
  follow: '追新、暂停和整理',
  quality: '质量',
  files: '文件',
  sources: '搜索来源',
  keywords: '搜索关键词',
  rapid: '秒传',
  validation: '验链',
  space: '剩余空间',
  postprocess: '完成后',
  other: '其他',
}
const SECTION_ORDER = Object.keys(SECTION_LABELS) as SectionKey[]

/** patchBody 的结果落在哪些分区的名字，按编辑页的顺序 */
export function changedSections(
  patch: Omit<SubscriptionPatch, 'expected_revision'> | null,
): string[] {
  if (!patch) return []
  const found = new Set<SectionKey>()
  for (const key of Object.keys(patch)) {
    if (key !== 'policy') found.add(sectionOf(key))
    else for (const name of Object.keys(patch.policy ?? {})) found.add(sectionOf(`policy.${name}`))
  }
  return SECTION_ORDER.filter((s) => found.has(s)).map((s) => SECTION_LABELS[s])
}

/** 按出现顺序去重的分区 */
export function errorSections(
  fields: ReadonlyArray<{ path: string; message?: string }>,
): SectionKey[] {
  const sections: SectionKey[] = []
  for (const { path } of fields) {
    const section = sectionOf(path)
    if (!sections.includes(section)) sections.push(section)
  }
  return sections
}

/** 后端 422 按分区合成表单上的错误：同一分区的字段说明用「；」连起来 */
export function serverErrors(
  fields: ReadonlyArray<{ path: string; message: string }>,
): DraftErrors {
  const errors: DraftErrors = {}
  for (const field of fields) {
    const section = sectionOf(field.path)
    const text = `${field.path}：${field.message}`
    errors[section] = errors[section] ? `${errors[section]}；${text}` : text
  }
  return errors
}
