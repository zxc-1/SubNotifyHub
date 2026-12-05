// features/subscriptions/cleanupView.ts —— 归档清理的展示规则
// 后端 application/usecases/media_workflows/subscription_lifecycle.py：
// - 归档（DELETE）时按订阅默认设置的 cleanup（archive_cloud / archive_strm，按账号模式时看这个账号）自动排清理，不经过预览；
// - 预览（cleanup/previews）的 actions：kind=cloud 是这个订阅转存到网盘的文件（before 里有名称、大小，
//   absolute_path 是它在网盘里的位置），kind=strm 是生成的 STRM（profile.output_root + before.relative_path）。
import type { SubscriptionDefaultsView } from '@/types/media'

type CleanupConfig = SubscriptionDefaultsView['cleanup']

export interface CleanupGroup {
  bindingId: string
  cloud: Array<{ name: string; size: number | null; path: string | null }>
  strm: string[]
  cloudBytes: number
}

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : null
}
const text = (value: unknown): string | null => (typeof value === 'string' && value ? value : null)

export function groupCleanup(actions: readonly unknown[]): CleanupGroup[] {
  const groups = new Map<string, CleanupGroup>()
  for (const raw of actions) {
    const action = record(raw)
    const bindingId = text(action?.binding_id)
    const before = record(action?.before)
    if (!action || !bindingId || !before) continue
    const group = groups.get(bindingId) ?? { bindingId, cloud: [], strm: [], cloudBytes: 0 }
    if (action.kind === 'cloud') {
      const size = typeof before.size === 'number' ? before.size : null
      group.cloud.push({
        name: text(before.name) ?? text(before.file_id) ?? '?',
        size,
        path: text(action.absolute_path),
      })
      group.cloudBytes += size ?? 0
    } else if (action.kind === 'strm') {
      const root = text(record(action.profile)?.output_root) ?? ''
      const relative = text(before.relative_path) ?? '?'
      group.strm.push(root ? `${root.replace(/\/+$/, '')}/${relative}` : relative)
    } else {
      continue
    }
    groups.set(bindingId, group)
  }
  return [...groups.values()]
}

/** 归档时按默认设置会不会顺带删网盘文件、STRM（同后端 SubscriptionCleanupConfig.archive_for） */
export function archiveDefaults(
  cleanup: CleanupConfig | undefined,
  bindingId: string | null,
): { cloud: boolean; strm: boolean } {
  if (!cleanup) return { cloud: false, strm: false }
  const accounts = cleanup.accounts ?? {}
  if (cleanup.mode === 'per_account' && bindingId && bindingId in accounts) {
    const enabled = accounts[bindingId] === true
    return { cloud: enabled, strm: enabled }
  }
  return { cloud: cleanup.archive_cloud === true, strm: cleanup.archive_strm === true }
}
