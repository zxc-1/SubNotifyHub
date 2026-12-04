// features/config/health.ts —— 首页后台检查结果（/admin/api/dashboard/services）
// 服务端每 60 秒用「已保存」的配置检查 emby / telegram / cloud115（core/services/dashboard_health.py），
// 和面板里的手动测试是两回事：手动测试用的是表单当前值。这里只读，失败时如实标记为不可用。

import { reactive } from 'vue'
import { useApi } from '@/composables/useApi'

export type HealthServiceId = 'emby' | 'telegram' | 'cloud115'

export interface HealthEntry {
  status: 'online' | 'warning' | 'offline' | string
  detail?: string
  latency_ms?: number
  checked_at?: string
  configured?: boolean
}

interface HealthState {
  loading: boolean
  failed: boolean
  fetchedAt: number
  services: Partial<Record<HealthServiceId, HealthEntry>>
}

const TTL_MS = 30_000
const IDS: HealthServiceId[] = ['emby', 'telegram', 'cloud115']

const state = reactive<HealthState>({ loading: false, failed: false, fetchedAt: 0, services: {} })
let inflight: Promise<void> | null = null

function toEntry(raw: unknown): HealthEntry | undefined {
  if (!raw || typeof raw !== 'object') return undefined
  const r = raw as Record<string, unknown>
  return {
    status: String(r.status ?? ''),
    detail: typeof r.detail === 'string' ? r.detail : undefined,
    latency_ms: typeof r.latency_ms === 'number' ? r.latency_ms : undefined,
    checked_at: typeof r.checked_at === 'string' ? r.checked_at : undefined,
    configured: typeof r.configured === 'boolean' ? r.configured : undefined,
  }
}

export function useServiceHealth() {
  const api = useApi()

  async function load(): Promise<void> {
    state.loading = true
    try {
      const data = await api.get<Record<string, unknown>>('/admin/api/dashboard/services')
      const next: HealthState['services'] = {}
      for (const id of IDS) next[id] = toEntry(data?.[id])
      state.services = next
      state.failed = false
      state.fetchedAt = Date.now()
    } catch {
      state.failed = true
    } finally {
      state.loading = false
    }
  }

  function ensure(): Promise<void> {
    if (inflight) return inflight
    if (state.fetchedAt && Date.now() - state.fetchedAt < TTL_MS) return Promise.resolve()
    inflight = load().finally(() => {
      inflight = null
    })
    return inflight
  }

  return { state, ensure }
}
