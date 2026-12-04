// stores/mediaCapabilities.ts —— 原生媒体后端是否可用、哪些功能可用
// 新导航和新页面都按这里开关：接口 404（后端没有原生路由）、enabled=false、网络错误或 5xx
// 一律记为不可用，此时导航和页面保持原样。登录后读一次，缓存 60 秒。
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { ApiError } from '@/api/errors'
import { tryUseMediaSystemApi } from '@/api/media/system'
import type { CapabilitiesView, FeatureView } from '@/types/media'

export type NativeStatus = 'unknown' | 'loading' | 'available' | 'unavailable'

const CACHE_MS = 60_000

export const useMediaCapabilities = defineStore('mediaCapabilities', () => {
  const api = tryUseMediaSystemApi()
  const status = ref<NativeStatus>('unknown')
  const data = ref<CapabilitiesView | null>(null)
  /** 不可用的原因：NOT_DEPLOYED、MEDIA_WORKFLOWS_DISABLED、NETWORK、HTTP_<状态码> 或后端错误码 */
  const reason = ref<string | null>(null)
  let loadedAt = 0
  let inflight: Promise<void> | null = null

  const available = computed(() => status.value === 'available')
  const subscriptionBackend = computed(() => data.value?.subscription_backend ?? null)

  function load(force = false): Promise<void> {
    if (inflight) return inflight
    const fresh = status.value !== 'unknown' && Date.now() - loadedAt < CACHE_MS
    if (!force && fresh) return Promise.resolve()
    if (status.value === 'unknown') status.value = 'loading'
    inflight = fetchCapabilities().finally(() => {
      loadedAt = Date.now()
      inflight = null
    })
    return inflight
  }

  async function fetchCapabilities(): Promise<void> {
    if (!api) {
      status.value = 'unavailable'
      reason.value = 'NO_API_CLIENT'
      return
    }
    try {
      const caps = await api.capabilities()
      data.value = caps
      status.value = caps.enabled ? 'available' : 'unavailable'
      reason.value = caps.enabled ? null : 'MEDIA_WORKFLOWS_DISABLED'
    } catch (err) {
      data.value = null
      status.value = 'unavailable'
      reason.value = unavailableReason(err)
    }
  }

  /** 按名字查功能，嵌套的用点号，例如 acquisition.rapid */
  function feature(name: string): FeatureView {
    if (!available.value || !data.value)
      return { available: false, reason: reason.value, actions: [] }
    let node: unknown = data.value.features
    for (const part of name.split('.')) {
      node = isRecord(node) ? node[part] : undefined
    }
    if (isRecord(node) && typeof node.available === 'boolean') return node as FeatureView
    return { available: false, reason: 'FEATURE_UNKNOWN', actions: [] }
  }

  return {
    status,
    data,
    reason,
    available,
    subscriptionBackend,
    load,
    refresh: () => load(true),
    feature,
  }
})

function unavailableReason(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 404) return 'NOT_DEPLOYED'
    return err.code ?? `HTTP_${err.status}`
  }
  return 'NETWORK'
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}
