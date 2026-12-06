// features/strm/taskDraft.ts —— 新建 / 编辑 STRM 任务的草稿
// 校验照后端：strm/task_models.py（名称 1–256 字、映射最多 100 条、映射 ID 不重复、开着的映射云盘目录不重复）、
// config.py 的 ServiceUrl（http / https、有主机、不带账号密码、查询串和 #）、StrmProfile.base_url（不能有空白）、
// StrmSchedule（时区要认得出）、strm/paths.py 的 safe_output_root（以 / 开头、不含 ..）。
// 输出目录在不在 MEDIA_STRM_ALLOWED_ROOTS 里前端不知道，保存时后端回 422 PATH_OUTSIDE_ALLOWED_ROOT；最终以服务端为准。
// 修改只提交改过的字段（strm_tasks.py 的 _resolve_definition 按字段合并）：映射表、定时、收尾改了就整个提交；
// 清空播放地址提交空字符串（null 会被当成缺字段报错），清空超时提交 null（按全局超时）。
// 账号建好后不能换（换了回 422「请为另一个账号创建新的 STRM 任务」），修改时不提交 binding_id。
import type { FieldError } from '@/api/media/errors'
import type { CloudAccountView, ConfigView, StrmTaskDefinition, StrmTaskView } from '@/types/media'
import type { StrmTaskChanges } from './api'
import { newMappingId } from './strmView'

export interface MappingDraft {
  mapping_id: string
  cloud_root_id: string
  output_root: string
  enabled: boolean
}

export interface TaskDraft {
  name: string
  binding_id: string
  enabled: boolean
  /** 空着：新映射用 STRM 设置里的默认地址，已有的映射保留原来的 */
  base_url: string
  schedule: { enabled: boolean; cron: string; timezone: string }
  mappings: MappingDraft[]
  /** 分钟；null 按全局超时 */
  timeout_minutes: number | null
  postprocess: { emby_refresh: boolean; notify: boolean }
}

/** 错误的键：字段名，或者 mapping:<映射 ID>:dir / mapping:<映射 ID>:output_root */
export type DraftErrors = Record<string, string>

/** 保存时交给页面的：新建交完整定义，修改只交改过的字段 */
export type TaskSave =
  | { kind: 'create'; definition: StrmTaskDefinition }
  | { kind: 'update'; changes: StrmTaskChanges }

/** 表单里要用的全局设置：STRM 设置的默认播放地址、STRM 任务的超时 */
export interface StrmDefaults {
  base_url: string
  timeout_seconds: number
}

/** 超时照 config.py 的 JobsConfig.timeout_for：strm.task 没单独设时用 strm.generate 的 */
export function defaultsOf(config: ConfigView): StrmDefaults {
  const jobs = config.values.jobs
  const byKind = jobs?.timeout_seconds_by_kind ?? {}
  return {
    base_url: config.values.strm?.base_url ?? '',
    timeout_seconds:
      byKind['strm.task'] ?? byKind['strm.generate'] ?? jobs?.default_timeout_seconds ?? 10800,
  }
}

/** 提交的映射顺序（后端 422 的 path_mappings.<序号> 按这个找） */
export function submittedMappingIds(save: TaskSave): string[] {
  const mappings =
    save.kind === 'create' ? save.definition.path_mappings : save.changes.path_mappings
  return (mappings ?? []).map((m) => m.mapping_id)
}

export const MAX_MAPPINGS = 100
const MAX_ID = 256
// 后端 StrmSchedule 的默认值
const DEFAULT_SCHEDULE = { enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' }

export const mappingKey = (id: string, part: 'dir' | 'output_root') => `mapping:${id}:${part}`

/** 新建时默认用哪个账号：核验过的默认账号，没有就第一个核验过的 */
export function defaultAccount(accounts: readonly CloudAccountView[]): CloudAccountView | null {
  const usable = accounts.filter((a) => a.state === 'verified')
  return usable.find((a) => a.is_default) ?? usable[0] ?? null
}

/** 新映射从账号的默认目录开始（cloud-accounts 一定给 default_root_id，没设过是根目录） */
export function startDir(account: CloudAccountView | null | undefined): string {
  return account?.default_root_id ?? ''
}

export function newDraft(accounts: readonly CloudAccountView[]): TaskDraft {
  const account = defaultAccount(accounts)
  return {
    name: '',
    binding_id: account?.binding_id ?? '',
    enabled: true,
    base_url: '',
    schedule: { ...DEFAULT_SCHEDULE },
    mappings: [
      { mapping_id: 'm1', cloud_root_id: startDir(account), output_root: '', enabled: true },
    ],
    timeout_minutes: null,
    postprocess: { emby_refresh: false, notify: false },
  }
}

export function draftOf(task: StrmTaskView): TaskDraft {
  const schedule = task.schedule ?? DEFAULT_SCHEDULE
  const postprocess = task.postprocess ?? { emby_refresh: false, notify: false }
  const seconds = task.task_timeout_seconds ?? null
  return {
    name: task.name,
    binding_id: task.binding_id,
    enabled: task.enabled,
    base_url: task.base_url ?? '',
    schedule: { enabled: schedule.enabled, cron: schedule.cron, timezone: schedule.timezone },
    mappings: (task.path_mappings ?? []).map((m) => ({ ...m })),
    timeout_minutes: seconds === null ? null : seconds / 60,
    postprocess: { emby_refresh: postprocess.emby_refresh, notify: postprocess.notify },
  }
}

/** 加一条映射：ID 不和这次编辑里出现过的重复（删了再加的不复用，免得后端当成同一条改目录） */
export function addMapping(
  draft: TaskDraft,
  account: CloudAccountView | null | undefined,
  seenIds: readonly string[],
): void {
  const id = newMappingId([...seenIds, ...draft.mappings.map((m) => m.mapping_id)])
  draft.mappings.push({
    mapping_id: id,
    cloud_root_id: startDir(account),
    output_root: '',
    enabled: true,
  })
}

/** 播放地址的问题（ServiceUrl + StrmProfile.base_url）；没问题是 null。STRM 设置也用 */
export function baseUrlProblem(value: string): string | null {
  const bad = '要写成 http:// 或 https:// 开头的地址，不能带账号密码、? 后面的参数和 #'
  if (/[\s\u0000-\u001f\u007f]/.test(value)) return '地址里不能有空格'
  let url: URL
  try {
    url = new URL(value)
  } catch {
    return bad
  }
  if (!['http:', 'https:'].includes(url.protocol) || !url.hostname) return bad
  if (url.username || url.password || url.search || url.hash) return bad
  return null
}

function timezoneOk(zone: string): boolean {
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: zone })
    return true
  } catch {
    return false
  }
}

function outputProblem(path: string): string | null {
  if (!path) return '填输出目录'
  if (!path.startsWith('/')) return '要写服务器上的绝对路径，以 / 开头'
  if (path.split('/').includes('..')) return '不能有 .. 这样的上级目录'
  if (path.length > MAX_ID) return `输出目录太长了（最多 ${MAX_ID} 个字）`
  return null
}

export interface ValidateContext {
  accounts: readonly CloudAccountView[]
  /** STRM 设置里的默认播放地址；null 是没读到（不知道有没有，就不要求填） */
  defaultBaseUrl: string | null
  isNew: boolean
}

export function validateDraft(draft: TaskDraft, ctx: ValidateContext): DraftErrors {
  const errors: DraftErrors = {}
  const name = draft.name.trim()
  if (!name) errors.name = '名称不能空着'
  else if (name.length > MAX_ID) errors.name = `名称太长了（最多 ${MAX_ID} 个字）`

  if (ctx.isNew) {
    const account = ctx.accounts.find((a) => a.binding_id === draft.binding_id)
    if (!account) errors.binding_id = '选一个网盘账号'
    else if (account.state !== 'verified') {
      errors.binding_id = '这个账号还没核验，先到「配置 → 网盘」核验'
    }
  }

  const baseUrl = draft.base_url.trim()
  if (baseUrl) {
    const problem = baseUrlProblem(baseUrl)
    if (problem) errors.base_url = problem
  } else if (ctx.defaultBaseUrl === '') {
    errors.base_url = 'STRM 设置里没有默认播放地址，这里要填'
  }

  const zone = draft.schedule.timezone.trim()
  if (!zone) errors.timezone = '时区不能空着'
  else if (!timezoneOk(zone)) errors.timezone = '认不出这个时区，写成 Asia/Shanghai 这样的'

  const minutes = draft.timeout_minutes
  if (minutes !== null && !(Number.isFinite(minutes) && Math.round(minutes * 60) >= 1)) {
    errors.timeout = '超时要大于 0 分钟'
  }

  if (draft.mappings.length > MAX_MAPPINGS) errors.mappings = `最多 ${MAX_MAPPINGS} 条映射`
  const usedDirs = new Set<string>()
  for (const m of draft.mappings) {
    if (!m.cloud_root_id) errors[mappingKey(m.mapping_id, 'dir')] = '选一个云盘目录'
    else if (m.enabled && usedDirs.has(m.cloud_root_id)) {
      errors[mappingKey(m.mapping_id, 'dir')] = '和上面一条开着的映射是同一个云盘目录'
    }
    if (m.enabled && m.cloud_root_id) usedDirs.add(m.cloud_root_id)
    const problem = outputProblem(m.output_root.trim())
    if (problem) errors[mappingKey(m.mapping_id, 'output_root')] = problem
  }
  return errors
}

const timeoutSeconds = (draft: TaskDraft) =>
  draft.timeout_minutes === null ? null : Math.round(draft.timeout_minutes * 60)

const mappingsOf = (draft: TaskDraft) =>
  draft.mappings.map((m) => ({
    mapping_id: m.mapping_id,
    cloud_root_id: m.cloud_root_id,
    output_root: m.output_root.trim(),
    enabled: m.enabled,
  }))

const scheduleOf = (draft: TaskDraft) => ({
  enabled: draft.schedule.enabled,
  cron: draft.schedule.cron,
  timezone: draft.schedule.timezone.trim(),
})

export function definitionOf(draft: TaskDraft): StrmTaskDefinition {
  return {
    name: draft.name.trim(),
    binding_id: draft.binding_id,
    base_url: draft.base_url.trim(),
    enabled: draft.enabled,
    schedule: scheduleOf(draft),
    path_mappings: mappingsOf(draft),
    postprocess: { ...draft.postprocess },
    task_timeout_seconds: timeoutSeconds(draft),
  }
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

/** 和打开时的任务比，只留改过的字段；没改返回空对象 */
export function changesOf(base: StrmTaskView, draft: TaskDraft): StrmTaskChanges {
  const before = draftOf(base)
  const changes: StrmTaskChanges = {}
  const name = draft.name.trim()
  if (name !== before.name) changes.name = name
  const baseUrl = draft.base_url.trim()
  if (baseUrl !== before.base_url) changes.base_url = baseUrl
  if (draft.enabled !== before.enabled) changes.enabled = draft.enabled
  if (!same(scheduleOf(draft), before.schedule)) changes.schedule = scheduleOf(draft)
  if (!same(mappingsOf(draft), before.mappings)) changes.path_mappings = mappingsOf(draft)
  if (!same(draft.postprocess, before.postprocess)) changes.postprocess = { ...draft.postprocess }
  const seconds = timeoutSeconds(draft)
  if (seconds !== (base.task_timeout_seconds ?? null)) changes.task_timeout_seconds = seconds
  return changes
}

const FIELD_OF: Record<string, string> = {
  name: 'name',
  binding_id: 'binding_id',
  base_url: 'base_url',
  task_timeout_seconds: 'timeout',
  path_mappings: 'mappings',
}

/**
 * 后端 422 的字段对到表单：path_mappings.<序号>.<字段> 按提交时的顺序找映射；
 * schedule.timezone 对到时区，schedule 的别的项对到定时；对不上的放到顶部（返回的 general）。
 */
export function serverErrors(
  fields: readonly FieldError[],
  mappingIds: readonly string[],
): { errors: DraftErrors; general: string[] } {
  const errors: DraftErrors = {}
  const general: string[] = []
  for (const field of fields) {
    const [head, index, part] = field.path.split('.')
    let key: string | undefined = FIELD_OF[head]
    if (head === 'schedule') key = index === 'timezone' ? 'timezone' : 'cron'
    if (head === 'path_mappings' && index !== undefined && mappingIds[Number(index)]) {
      key = mappingKey(mappingIds[Number(index)], part === 'output_root' ? 'output_root' : 'dir')
    }
    if (key && !errors[key]) errors[key] = field.message
    else if (!key) general.push(field.path ? `${field.path}：${field.message}` : field.message)
  }
  return { errors, general }
}

/** 秒数写成「3 小时」「90 分钟」这样 */
export function durationText(seconds: number): string {
  if (seconds % 3600 === 0) return `${seconds / 3600} 小时`
  if (seconds % 60 === 0) return `${seconds / 60} 分钟`
  return `${seconds} 秒`
}
