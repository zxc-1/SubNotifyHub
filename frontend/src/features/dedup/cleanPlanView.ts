// features/dedup/cleanPlanView.ts —— 清理预览的人话
// 后端 clean_plan_service 逐文件给出 remote_action / local_action / allowed / warnings；
// 这里翻译成「会做什么」和「为什么不能做」。不可执行的文件如实列出并跳过，其余照常执行。

export interface CleanPlanItemView {
  file_id: string
  allowed?: boolean
  status?: string
  remote_action?: string
  local_action?: string
  warnings?: string[]
  size_bytes?: number
  /** 预览时冻结的来源判定；ownership 区分「分享引用」和「归属没确认」 */
  provenance?: { ownership?: string } | null
}

export interface PlanItemText {
  tone: 'ok' | 'block'
  action: string
  note: string
}

// 已知拦截原因 → 人话（services/dedup/services/clean_plan_service.py、local_quarantine.py）
const WARNING_TEXT: Record<string, string> = {
  RECOMMENDED_FILE_NOT_CLEANABLE: '这是保留的版本',
  REMOTE_OWNERSHIP_UNVERIFIED: '无法确认网盘文件归属，不删除远端',
  LOCAL_QUARANTINE_REQUIRED: '本地 .strm 隔离失败，远端也不动',
  LOCAL_PATH_OUTSIDE_ROOT: '.strm 不在允许清理的目录里',
  LOCAL_PATH_NOT_STRM: '不是 .strm 文件，不做本地隔离',
  LOCAL_PATH_NOT_ABSOLUTE: '.strm 路径无效',
  LOCAL_SOURCE_NOT_FOUND: '本地 .strm 文件已不存在',
  LOCAL_SOURCE_NOT_FILE: '本地路径不是文件',
  SOURCE_CHANGED_AFTER_PREVIEW: '预览后文件有变化，请重新预览',
  QUARANTINE_CONFLICT: '隔离区已有同名文件',
  QUARANTINE_ROOT_NOT_FOUND: '隔离目录未配置或不存在',
  QUARANTINE_ROOT_INSIDE_MEDIA_ROOT: '隔离目录配置在媒体目录里，已拒绝',
  QUARANTINE_PATH_OUTSIDE_ROOT: '隔离目标不在隔离目录里',
  QUARANTINE_PATH_NOT_ABSOLUTE: '隔离目标路径无效',
  QUARANTINE_PATH_NOT_STRM: '隔离目标不是 .strm',
  QUARANTINE_COPY_VERIFY_FAILED: '隔离副本校验失败',
  FILE_NOT_IN_INDEX: '扫描结果里已没有这个文件，请重新扫描',
  DIFFERENT_EPISODE_FROM_KEPT: '和保留的文件不是同一集，不是重复版本',
  EPISODE_UNVERIFIED_AGAINST_KEPT: '认不出和保留的文件是不是同一集 / 同一段，先不清理；重新扫描后会分开',
}

function isExecutable(item: CleanPlanItemView): boolean {
  return item.allowed !== false && item.status !== 'blocked'
}

// 可执行项「怎么找回」：远端进 115 回收站可恢复；只隔离 .strm 时远端不动，按归属说清为什么不动
function recoveryNote(item: CleanPlanItemView, remote: string, local: string): string {
  const quarantined = local === 'quarantine'
  if (remote === 'trash') return quarantined ? '可在 115 回收站恢复，.strm 可从隔离区取回' : '可在 115 回收站恢复'
  if (remote === 'move') return '文件移到 115 目标目录，随时可以移回'
  if (!quarantined) return '执行后可在 115 找回'
  return item.provenance?.ownership === 'shared_reference'
    ? '远端是分享引用，不删除远端文件'
    : '无法确认网盘文件归属，只隔离本地 .strm，不删除远端'
}

export function describePlanItem(item: CleanPlanItemView): PlanItemText {
  const remote = item.remote_action ?? 'none'
  const local = item.local_action ?? 'none'
  if (isExecutable(item)) {
    const steps: string[] = []
    if (remote === 'trash') steps.push('移入 115 回收站')
    if (remote === 'move') steps.push('移到 115 指定目录')
    if (local === 'quarantine') steps.push('.strm 移入隔离区')
    return { tone: 'ok', action: steps.join('，') || '清理', note: recoveryNote(item, remote, local) }
  }
  const warnings = item.warnings ?? []
  // 没有任何远端 / 本地动作：Emby 本地文件，系统删不了
  if (!warnings.length && remote === 'none' && local === 'none') {
    return { tone: 'block', action: '不支持自动清理', note: 'NAS 本地文件需要你手动删除' }
  }
  const known = warnings.map((w) => WARNING_TEXT[w]).filter(Boolean)
  const note = known.length ? known.join('；') : `后端判定不能安全清理（${warnings.join(', ') || '未知原因'}）`
  return { tone: 'block', action: '不会清理', note }
}

export function planCounts(items: CleanPlanItemView[]): { executable: number; skipped: number; bytes: number } {
  let executable = 0
  let bytes = 0
  for (const it of items) {
    if (!isExecutable(it)) continue
    executable += 1
    bytes += Number(it.size_bytes ?? 0)
  }
  return { executable, skipped: items.length - executable, bytes }
}
