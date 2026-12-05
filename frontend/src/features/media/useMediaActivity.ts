// features/media/useMediaActivity.ts —— 媒体管理页头「进行中」呼吸点的数据源
// 让用户在任意媒体子页都能看到秒传是否有任务在跑。只取全量计数（limit=1 + status_counts），不拉列表；
// 状态模块级共享，短时间内切子页不重复请求。纯展示：请求失败时保持不亮，401 等由 ApiClient 统一处理。
import { hasInjectionContext, inject, readonly, ref } from 'vue'
import { API_KEY } from '@/composables/useApi'
import { isRunningTask } from '@/features/rapid/utils'

const REFRESH_MIN_INTERVAL_MS = 5_000

const rapid = ref(false)
let lastRefreshAt = 0
let inflight: Promise<void> | null = null

interface TaskCountsPage {
  status_counts?: Record<string, number>
}

// 等待确认是「需要用户处理」而不是「正在跑」，不点亮呼吸点
function hasActiveRapidTask(counts: Record<string, number>): boolean {
  return Object.entries(counts).some(([status, n]) => n > 0 && status !== 'awaiting_confirmation' && isRunningTask(status))
}

export function useMediaActivity() {
  // 顶栏这类外壳组件也会用：没注入 ApiClient 的单测里不请求、不亮
  const api = hasInjectionContext() ? inject(API_KEY, null) : null

  async function load(): Promise<void> {
    if (!api) return
    try {
      const raw = await api.get<{ data?: TaskCountsPage } & TaskCountsPage>('/api/netdisk-rapid/tasks', { limit: 1 }, { noCache: true })
      const page = raw?.data ?? raw
      rapid.value = hasActiveRapidTask(page?.status_counts ?? {})
    } catch {
      rapid.value = false
    }
  }

  async function refresh(opts: { force?: boolean } = {}): Promise<void> {
    if (inflight) return inflight
    if (!opts.force && Date.now() - lastRefreshAt < REFRESH_MIN_INTERVAL_MS) return
    lastRefreshAt = Date.now()
    inflight = load().finally(() => {
      inflight = null
    })
    return inflight
  }

  return { rapid: readonly(rapid), refresh }
}

export function _resetMediaActivityForTest(): void {
  rapid.value = false
  lastRefreshAt = 0
  inflight = null
}
