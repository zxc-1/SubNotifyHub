// features/dashboard/mediaBackend.ts —— 首页「媒体后端」服务卡（原生媒体后端可用时才显示）
// 读 /api/media/health：没就绪、暂停、待核实、过期租约折成一张卡的状态；503 时显示后端给的原因。
// MediaHelp 卡片不动：两套后端并存期间各看各的。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { describeMediaError } from '@/api/media/errors'
import { tryUseMediaSystemApi } from '@/api/media/system'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type { HealthView } from '@/types/media'
import type { ServiceState } from './api'

export function mediaBackendState(health: HealthView): ServiceState {
  const base = { configured: true, mode: health.subscription_backend }
  if (!health.backend_ready)
    return { ...base, status: 'offline', detail: health.backend_reason ?? '还没就绪' }
  if (health.queue_paused) return { ...base, status: 'warning', detail: '已暂停领取' }
  if (health.scheduler_paused) return { ...base, status: 'warning', detail: '定时已暂停' }
  if (health.pending_unknown_count > 0)
    return { ...base, status: 'warning', detail: `${health.pending_unknown_count} 项待核实` }
  if (health.stale_lease_count > 0)
    return { ...base, status: 'warning', detail: `${health.stale_lease_count} 个租约过期` }
  const running = health.job_counts.running ?? 0
  return { ...base, status: 'online', detail: running > 0 ? `${running} 个任务在跑` : '运行中' }
}

export function mediaBackendError(err: unknown): ServiceState {
  const code = err instanceof ApiError ? (err.code ?? `HTTP_${err.status}`) : undefined
  return { configured: true, status: 'offline', detail: describeMediaError(err).title, error: code }
}

export function useMediaBackendCard() {
  const caps = useMediaCapabilities()
  const api = tryUseMediaSystemApi()
  const state = ref<ServiceState | null>(null)
  const visible = computed(() => caps.available)
  let controller: AbortController | null = null

  async function refresh(): Promise<void> {
    if (!api || !caps.available) return
    controller?.abort('superseded')
    const own = new AbortController()
    controller = own
    try {
      const health = await api.health(own.signal)
      if (controller === own) state.value = mediaBackendState(health)
    } catch (err) {
      if (controller !== own || err instanceof AbortError) return
      state.value = mediaBackendError(err)
    }
  }

  watch(
    visible,
    (shown) => {
      if (shown) void refresh()
      else state.value = null
    },
    { immediate: true },
  )
  onBeforeUnmount(() => controller?.abort('unmounted'))

  return { visible, state, refresh }
}
