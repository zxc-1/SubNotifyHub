// features/strm/strmView.ts —— STRM 页的显示规则
// 任务的每条映射各有一个 profile（后端 strm_tasks.py：mapping_set_id 是任务 ID），
// 任务视图里没有 profile_id，按任务 ID + 云盘根 + 输出根对上；不属于任何现有任务的 profile
// （例如订阅引用的、任务归档后留下的）放「其他生成配置」。
import { rootIdOf } from '@/api/media/directories'
import { cronText } from '@/features/media/cron'
import type {
  CloudAccountView,
  StrmProfileView,
  StrmTaskMapping,
  StrmTaskView,
} from '@/types/media'
import { formatDateTime } from '@/utils/format'

export type Tone = 'success' | 'info' | 'warning' | 'error' | 'neutral'
export interface Labeled {
  label: string
  tone: Tone
}

export interface MappingRow {
  mapping: StrmTaskMapping
  /** 这条映射的 profile；还没保存成功或已归档时是 null */
  profile: StrmProfileView | null
}
export interface TaskRow {
  task: StrmTaskView
  mappings: MappingRow[]
}

const belongs = (task: StrmTaskView, mapping: StrmTaskMapping) => (p: StrmProfileView) =>
  p.mapping_set_id === task.task_id &&
  p.cloud_root_id === mapping.cloud_root_id &&
  p.output_root === mapping.output_root

export function taskRows(
  tasks: readonly StrmTaskView[],
  profiles: readonly StrmProfileView[],
): TaskRow[] {
  return tasks.map((task) => ({
    task,
    mappings: (task.path_mappings ?? []).map((mapping) => ({
      mapping,
      profile: profiles.find(belongs(task, mapping)) ?? null,
    })),
  }))
}

export function looseProfiles(
  tasks: readonly StrmTaskView[],
  profiles: readonly StrmProfileView[],
): StrmProfileView[] {
  const owners = new Set(tasks.map((t) => t.task_id))
  return profiles.filter((p) => !p.mapping_set_id || !owners.has(p.mapping_set_id))
}

/** 云盘目录怎么写：后端只给目录 ID，认得出的写根目录 / 账号默认目录 */
export function dirLabel(account: CloudAccountView | undefined, rootId: string): string {
  if (account && rootId === rootIdOf(account.provider_id)) return '根目录'
  if (account && rootId === account.default_root_id) return `账号默认目录（ID ${rootId}）`
  return `目录 ID ${rootId}`
}

/** 新映射的 ID：m1、m2… 取第一个没用过的 */
export function newMappingId(existing: readonly string[]): string {
  for (let i = 1; ; i++) {
    if (!existing.includes(`m${i}`)) return `m${i}`
  }
}

export function scheduleText(
  schedule: { enabled: boolean; cron: string; timezone: string },
  nextRunAtMs: number | null,
): string {
  if (!schedule.enabled) return '不定时'
  const base = `${cronText(schedule.cron)}（${schedule.timezone}）`
  return nextRunAtMs === null
    ? base
    : `${base} · 下次 ${formatDateTime(new Date(nextRunAtMs).toISOString())}`
}

const PLAY_MODES: Record<string, string> = { auto: '自动', redirect: '302 跳转', proxy: '本机代理' }
export const playModeLabel = (mode: string): string => PLAY_MODES[mode] ?? mode

/** 产物状态；下拉筛选按这个顺序 */
export const ARTIFACT_STATES: ReadonlyArray<{ value: string } & Labeled> = [
  { value: 'committed', label: '已生成', tone: 'success' },
  { value: 'planned', label: '待生成', tone: 'info' },
  { value: 'writing', label: '正在写', tone: 'info' },
  { value: 'missing', label: '文件不见了', tone: 'error' },
  { value: 'conflict', label: '有冲突', tone: 'warning' },
  { value: 'revoked', label: '已撤销', tone: 'neutral' },
]

function lookup(table: ReadonlyArray<{ value: string } & Labeled>, value: string): Labeled {
  const hit = table.find((s) => s.value === value)
  return hit ? { label: hit.label, tone: hit.tone } : { label: value, tone: 'neutral' }
}

export const artifactState = (state: string): Labeled => lookup(ARTIFACT_STATES, state)

// 最近接收的复制（services/media_workflows/strm/play_copies.py 的 mw_play_copies.state）
const COPY_STATES: ReadonlyArray<{ value: string } & Labeled> = [
  { value: 'ready', label: '可以播放', tone: 'success' },
  { value: 'pending', label: '正在复制', tone: 'info' },
  { value: 'deleting', label: '正在清理', tone: 'warning' },
  { value: 'deleted', label: '已清理', tone: 'neutral' },
]
export const copyState = (state: string): Labeled => lookup(COPY_STATES, state)
