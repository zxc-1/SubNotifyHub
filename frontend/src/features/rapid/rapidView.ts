// features/rapid/rapidView.ts —— 秒传任务列表的展示派生：标题、集号、来源 → 目标、批量汇总、修复入口、分享链接识别来源
// 纯函数，不碰任务状态。口径对齐后端：批量计数 task_store.recompute_batch_counters，
// 分享域名 provider_registry.SUPPORTED_SHARE_PROVIDERS，凭据错误码 credentials.py / runtime_factory.py。

import type { RapidBatchView, RapidMediaInfo, RapidTaskView } from './types'
import { isByteProgressTask, progressPercent, providerLabel, statusMeta, taskFileName } from './utils'

// ============ 集号 ============

const SXXEXX = /(?:^|[^A-Z0-9])S(\d{1,3})[\s._-]*E(\d{1,4})(?![0-9])/i
const CN_EPISODE = /第\s*(\d{1,4})\s*[集话話]/
// 只有集号的写法：两侧必须是分隔符，避免把 Se7en、H.265 之类当集号
const BARE_EPISODE = /(?:^|[\s._\-[(])EP?(\d{1,4})(?=$|[\s._\-\])])/i
const pad2 = (n: string) => n.padStart(2, '0')

/** 文件名里的集号：「S02E03」「E12」「第 128 集」；认不出返回空串 */
export function episodeTag(fileName: string): string {
  const name = String(fileName || '')
  const se = name.match(SXXEXX)
  if (se) return `S${pad2(se[1])}E${pad2(se[2])}`
  const cn = name.match(CN_EPISODE)
  if (cn) return `第 ${Number(cn[1])} 集`
  const bare = name.match(BARE_EPISODE)
  return bare ? `E${pad2(bare[1])}` : ''
}

// ============ 标题 ============

export interface TaskTitle {
  title: string
  year: number | null
  matched: boolean
  file: string
}

/** TMDB 命中用片名 + 年份；没命中直接用原始文件名（只靠解析猜出来的片名不当成片名展示） */
export function taskTitle(task: RapidTaskView, media: RapidMediaInfo | null | undefined): TaskTitle {
  const file = taskFileName(task)
  if (media?.matched && media.title) return { title: media.title, year: media.year ?? null, matched: true, file }
  return { title: file, year: null, matched: false, file }
}

// ============ 来源 → 目标 ============

function isPowerListTask(task: RapidTaskView): boolean {
  const mode = String(task.transfer_mode || '')
  return task.provider === 'openlist' || String(task.source_type || '').startsWith('openlist') || mode.startsWith('openlist') || task.status === 'moving'
}

function isMoveTask(task: RapidTaskView): boolean {
  return task.transfer_mode === 'openlist_move' || task.status === 'moving'
}

/** 目标目录名后端还没有（只有 cid），先显示「115 根目录」/「115 目录 ···7221」 */
export function targetDirText(cid: string | null | undefined): string {
  const c = String(cid ?? '').trim()
  if (!c || c === '0') return '115 根目录'
  return `115 目录 ···${c.slice(-4)}`
}

/** 列表行的「来源 → 目标」：来源写网盘中文名；移动任务与详情抽屉同口径，不暴露内部来源和目录 */
export function routeText(task: RapidTaskView): { from: string; to: string } {
  if (isMoveTask(task)) return { from: 'PowerList', to: '115' }
  const from = isPowerListTask(task) ? 'PowerList' : providerLabel(task.provider)
  return { from, to: targetDirText(task.target_cid) }
}

// ============ 进行中：同一批量聚合成一行 ============

export type ActiveEntry = { kind: 'task'; task: RapidTaskView } | { kind: 'batch'; batchId: string; tasks: RapidTaskView[] }

/** 进行中列表的行：同一 batch_id 的子任务聚合成一行，放在第一个子任务的位置 */
export function groupActive(tasks: RapidTaskView[]): ActiveEntry[] {
  const out: ActiveEntry[] = []
  const batches = new Map<string, RapidTaskView[]>()
  for (const task of tasks) {
    if (!task.batch_id) {
      out.push({ kind: 'task', task })
      continue
    }
    const group = batches.get(task.batch_id)
    if (group) {
      group.push(task)
      continue
    }
    const fresh = [task]
    batches.set(task.batch_id, fresh)
    out.push({ kind: 'batch', batchId: task.batch_id, tasks: fresh })
  }
  return out
}

// ============ 批量汇总 ============

export type SegmentTone = 'ok' | 'err' | 'skip' | 'run' | 'wait'

export interface BatchSegment {
  tone: SegmentTone
  count: number
  /** 只有一个子任务在跑、且有字节进度时，「进行中」段内部再画出它的百分比 */
  fill: number | null
}

export interface BatchSummary {
  total: number
  parts: Array<{ text: string; tone: SegmentTone }>
  segments: BatchSegment[]
  /** 子任务不多时一集一格，多了按状态成段 */
  perItem: boolean
}

const PER_ITEM_MAX = 30

/**
 * 批量行的分段进度与文字。计数优先用批量视图（覆盖未加载、已结束的子任务；running 不含 pending，
 * 与后端 recompute_batch_counters 一致）；视图还没取到时只按已加载的进行中子任务汇总。
 * 总数里扣掉已知的部分就是「等待」：pending、待确认，以及目录还没展开完的。
 */
export function batchSummary(active: RapidTaskView[], view: RapidBatchView | null | undefined): BatchSummary {
  const runningChildren = active.filter((t) => t.status !== 'pending')
  const ok = view?.success_count ?? 0
  const err = view?.failed_count ?? 0
  const skipped = view?.skipped_count ?? 0
  const cancelled = view?.cancelled_count ?? 0
  const run = view ? view.running_count : runningChildren.length
  const total = view ? Math.max(view.total_count ?? 0, view.discovered_count, ok + err + skipped + cancelled + run) : active.length
  const wait = Math.max(0, total - ok - err - skipped - cancelled - run)

  let runText = `${run} 处理中`
  let fill: number | null = null
  const solo = run === 1 && runningChildren.length === 1 ? runningChildren[0] : null
  if (solo) {
    const byteProgress = isByteProgressTask(String(solo.status)) && solo.total_bytes > 0
    if (byteProgress) fill = progressPercent(solo.progress_bytes, solo.total_bytes)
    runText = `1 ${statusMeta(String(solo.status)).label}${fill != null ? ` ${fill}%` : ''}`
  }

  const parts: BatchSummary['parts'] = []
  if (ok) parts.push({ text: `${ok} 已入库`, tone: 'ok' })
  if (run) parts.push({ text: runText, tone: 'run' })
  if (err) parts.push({ text: `${err} 失败`, tone: 'err' })
  if (skipped) parts.push({ text: `${skipped} 已跳过`, tone: 'skip' })
  if (cancelled) parts.push({ text: `${cancelled} 已取消`, tone: 'skip' })
  if (wait) parts.push({ text: `${wait} 等待`, tone: 'wait' })

  const segments: BatchSegment[] = []
  const seg = (tone: SegmentTone, count: number, segFill: number | null = null) => {
    if (count > 0) segments.push({ tone, count, fill: segFill })
  }
  seg('ok', ok)
  seg('err', err)
  seg('skip', skipped + cancelled)
  seg('run', run, fill)
  seg('wait', wait)

  return { total, parts, segments, perItem: total <= PER_ITEM_MAX }
}

/** 批量行标题旁的数量：同一季写「S01 · 5 集」，剧集写「N 集」，其余写「N 个文件」 */
export function batchCountLabel(tasks: RapidTaskView[], total: number, media: RapidMediaInfo | null | undefined): string {
  const seasons = new Set(tasks.map((t) => taskFileName(t).match(SXXEXX)?.[1]).filter((s): s is string => !!s))
  const allTagged = tasks.length > 0 && tasks.every((t) => SXXEXX.test(taskFileName(t)))
  if (allTagged && seasons.size === 1) return `S${pad2([...seasons][0])} · ${total} 集`
  const tv = media?.kind === 'tv' || tasks.some((t) => episodeTag(taskFileName(t)))
  return tv ? `${total} 集` : `${total} 个文件`
}

// ============ 修复入口 ============

export interface FixHint {
  text: string
  to: string
}

// 只给用户在配置页就能修好的错误指路：115 Cookie 缺失、来源账号未登录或失效
const FIX_HINTS: Record<string, FixHint> = {
  TARGET_AUTH_MISSING: { text: '到配置页填写 115 网盘 Cookie', to: '/admin/config?service=cloud115' },
  NATIVE_ACCOUNT_UNAVAILABLE: { text: '到配置页「秒传」重新登录这个来源', to: '/admin/config?service=rapid' },
  NATIVE_AUTH_REQUIRED: { text: '到配置页「秒传」重新登录这个来源', to: '/admin/config?service=rapid' },
}

export function fixHint(code: string | null | undefined): FixHint | null {
  return (code && FIX_HINTS[code]) || null
}

// ============ 分享链接识别来源 ============

/** 分享域名表，与后端 provider_registry.SUPPORTED_SHARE_PROVIDERS 一致（rapid-view.test.ts 校验同步） */
export const SHARE_HOSTS: Record<string, string[]> = {
  quark_share: ['pan.quark.cn'],
  uc_share: ['drive.uc.cn'],
  baidu_share: ['pan.baidu.com'],
  '123_share': ['123pan.com', '123pan.cn'],
  '189_share': ['cloud.189.cn'],
  thunder_share: ['pan.xunlei.com'],
  pikpak_share: ['mypikpak.com'],
  aliyun_share: ['alipan.com', 'aliyundrive.com'],
  guangya_share: ['guangyapan.com'],
}

/** 粘贴的分享链接属于哪个网盘（只用来显示来源标签；真正识别以后端为准）。不是 http(s) 链接或认不出返回 null */
export function providerFromShareUrl(raw: string): string | null {
  let host: string
  try {
    const url = new URL(String(raw || '').trim())
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null
    host = url.hostname.toLowerCase().replace(/\.$/, '')
  } catch {
    return null
  }
  for (const [provider, hosts] of Object.entries(SHARE_HOSTS)) {
    if (hosts.some((h) => host === h || host.endsWith(`.${h}`))) return provider
  }
  return null
}
