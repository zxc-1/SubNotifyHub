// features/media/useMediaJobActivity.ts —— 原生媒体任务「进行中」小圆点的数据源（设计第 5 节）
// 顶栏「任务」和任务组页头的「任务中心」在任意页面都能看到有没有任务在跑。只读 /health 的 job_counts，
// 不拉任务列表；状态模块级共享，短时间内切页不重复请求。纯展示：读不到就不亮，401 等由 ApiClient 统一处理。
import { readonly, ref } from 'vue'
import { tryUseMediaSystemApi } from '@/api/media/system'

const REFRESH_MIN_INTERVAL_MS = 5_000
/** 和调度台「进行中」一栏同一组状态；排队中的不算 */
const ACTIVE_STATES = ['running', 'waiting_external', 'reconciling', 'cancel_requested']

const active = ref(false)
let lastRefreshAt = 0
let inflight: Promise<void> | null = null

export function useMediaJobActivity() {
  // 在 setup 里取：inject 只能在组件上下文里用；单测里没注入 ApiClient 时为 null，不亮
  const api = tryUseMediaSystemApi()

  async function load(): Promise<void> {
    if (!api) return
    try {
      const health = await api.health()
      active.value = ACTIVE_STATES.some((state) => (health.job_counts[state] ?? 0) > 0)
    } catch (err) {
      active.value = false
      console.debug('[media] /health 没读到，任务进行中的小圆点先不亮：', err)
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

  return { active: readonly(active), refresh }
}

export function _resetMediaJobActivityForTest(): void {
  active.value = false
  lastRefreshAt = 0
  inflight = null
}
