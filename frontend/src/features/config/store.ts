// features/config/store.ts —— admin_config 全局状态
// 分区：configData（original/current）/ services（连接状态）/ active service。

import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError } from '@/api/errors'
import { useConfigApi, type ServiceId, type ServiceState } from './api'
import { diffKeys, dirtyByService, serviceOf } from './utils'
import { flattenConfig, normalizeListFields, unflattenPayload } from './fieldRegistry'

function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}
function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}

const SERVICE_STATUS_STORAGE_KEY = 'subnotifyhub:config-service-status:v1'
const SERVICE_IDS = [
  'emby',
  'tmdb',
  'webhook',
  'notifier',
  'telegram',
  'cloud115',
  'rapid',
  'cd2',
  'forward',
  'hdhive',
] as const satisfies readonly ServiceId[]

const RESTORABLE_SERVICE_IDS = new Set<ServiceId>([
  'emby',
  'webhook',
  'notifier',
  'telegram',
  'cloud115',
  'cd2',
  'forward',
])

function createInitialServiceStates(): Record<ServiceId, ServiceState> {
  return {
    emby: { status: 'idle' },
    tmdb: { status: 'idle' },
    webhook: { status: 'idle' },
    notifier: { status: 'idle' },
    telegram: { status: 'idle' },
    cloud115: { status: 'idle' },
    rapid: { status: 'idle' },
    cd2: { status: 'idle' },
    forward: { status: 'idle' },
    hdhive: { status: 'idle' },
  }
}

function isBrowserStorageAvailable(): boolean {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
}

function normalizeStoredServiceState(value: unknown): ServiceState | null {
  if (!value || typeof value !== 'object') return null
  const raw = value as Partial<ServiceState>
  if (
    raw.status !== 'ok' &&
    raw.status !== 'warn' &&
    raw.status !== 'err' &&
    raw.status !== 'idle'
  ) {
    return null
  }
  const state: ServiceState = { status: raw.status }
  if (typeof raw.latency_ms === 'number' && Number.isFinite(raw.latency_ms)) {
    state.latency_ms = raw.latency_ms
  }
  if (typeof raw.message === 'string') state.message = raw.message
  if (typeof raw.ts === 'number' && Number.isFinite(raw.ts)) state.ts = raw.ts
  if (raw.source === 'auto' || raw.source === 'edit' || raw.source === 'manual') {
    state.source = raw.source
  } else if (state.status === 'ok' || state.status === 'warn' || state.status === 'err') {
    state.source = 'manual'
  }
  return state
}

function loadStoredServiceStates(): Partial<Record<ServiceId, ServiceState>> {
  if (!isBrowserStorageAvailable()) return {}
  try {
    const raw = window.localStorage.getItem(SERVICE_STATUS_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Record<string, unknown>
    const out: Partial<Record<ServiceId, ServiceState>> = {}
    for (const id of SERVICE_IDS) {
      if (!RESTORABLE_SERVICE_IDS.has(id)) continue
      const state = normalizeStoredServiceState(parsed[id])
      if (state) out[id] = state
    }
    return out
  } catch {
    return {}
  }
}

function saveStoredServiceStates(states: Record<ServiceId, ServiceState>): void {
  if (!isBrowserStorageAvailable()) return
  try {
    const previous = loadStoredServiceStates()
    const serializable: Partial<Record<ServiceId, ServiceState>> = {}
    for (const id of SERVICE_IDS) {
      if (!RESTORABLE_SERVICE_IDS.has(id)) continue
      const state = states[id]
      if (!state) continue
      if (state.status === 'loading' || state.source === 'edit') {
        if (previous[id]) serializable[id] = previous[id]
        continue
      }
      serializable[id] = {
        status: state.status,
        ...(typeof state.latency_ms === 'number' ? { latency_ms: state.latency_ms } : {}),
        ...(state.message ? { message: state.message } : {}),
        ...(typeof state.ts === 'number' ? { ts: state.ts } : {}),
        ...(state.source ? { source: state.source } : {}),
      }
    }
    window.localStorage.setItem(SERVICE_STATUS_STORAGE_KEY, JSON.stringify(serializable))
  } catch {
    // 浏览器存储不可写时，保持页面内状态即可。
  }
}

function countConfiguredList(value: unknown): number {
  if (Array.isArray(value)) {
    return value.map((item) => String(item ?? '').trim()).filter(Boolean).length
  }
  if (typeof value === 'string') {
    return value
      .split(/[,\s]+/)
      .map((item) => item.trim())
      .filter(Boolean).length
  }
  return 0
}

function hasConfiguredSecret(value: unknown): boolean {
  return typeof value === 'string' && value.trim().length > 0
}

function buildWebhookDerivedState(flat: Record<string, unknown>): ServiceState {
  const secretSet = hasConfiguredSecret(flat.settings_webhook_secret)
  const allowedIpsCount = countConfiguredList(flat.settings_webhook_allowed_ips)
  const summary = `${secretSet ? 'Secret 已配' : '无 Secret'} · ${allowedIpsCount} 个 IP`
  if (!secretSet && allowedIpsCount === 0) {
    return {
      status: 'warn',
      message: '既无 Secret 也无 IP 白名单：任何来源都可调用 webhook',
      source: 'auto',
    }
  }
  return { status: 'ok', message: summary, source: 'auto' }
}

function isProbeSuccess(result: unknown): boolean {
  if (typeof result === 'object' && result !== null && 'ok' in result) {
    return (result as { ok?: unknown }).ok !== false
  }
  return true
}

function sameFieldValue(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    if (!Object.is(a[i], b[i])) return false
  }
  return true
}

export const useConfigStore = defineStore('config', () => {
  const api = useConfigApi()
  const appStore = useAppStore()

  const ready = ref(false)
  const loading = ref(false)
  const saving = ref(false)
  const error = ref<string | null>(null)
  const lastSavedAt = ref<number | null>(null)

  // 原始 & 当前快照
  const original = reactive<Record<string, unknown>>({})
  const current = reactive<Record<string, unknown>>({})

  const activeService = ref<ServiceId>('emby')

  // 各服务连接状态
  const services = reactive<Record<ServiceId, ServiceState>>({
    ...createInitialServiceStates(),
    ...loadStoredServiceStates(),
  })

  // ----- dirty 状态 -----

  const dirtyKeys = computed<string[]>(() => diffKeys(original, current))
  const dirtyCount = computed(() => dirtyKeys.value.length)
  const dirtyByServiceMap = computed(() => dirtyByService(original, current))
  const isDirty = computed(() => dirtyCount.value > 0)

  // ----- actions -----

  function applySnapshot(cfg: Record<string, unknown>): void {
    const flat = flattenConfig(cfg)
    normalizeListFields(flat)
    for (const k of Object.keys(original)) delete original[k]
    for (const k of Object.keys(current)) delete current[k]
    Object.assign(original, flat)
    // deep copy 数组/对象类型，避免 current 与 original 共享引用导致 dirty 检测失效
    const cloned: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(flat)) {
      if (Array.isArray(v)) cloned[k] = v.slice()
      else cloned[k] = v
    }
    Object.assign(current, cloned)
  }

  async function loadConfig(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const snap = await api.config.load()
      const cfg = (snap.config ?? {}) as Record<string, unknown>
      applySnapshot(cfg)
      setServiceState('webhook', buildWebhookDerivedState(current))
      lastSavedAt.value = Date.now()
      ready.value = true
      appStore.markSynced()
    } catch (err) {
      if (!isAbort(err)) error.value = describeError(err)
    } finally {
      loading.value = false
    }
  }

  async function saveConfig(): Promise<{ ok: boolean; detail?: string }> {
    if (!isDirty.value || saving.value) return { ok: true }
    saving.value = true
    try {
      // 收集 dirty 字段 → unflatten 为 { group: { field: v } } 嵌套结构
      const flat: Record<string, unknown> = {}
      for (const k of dirtyKeys.value) flat[k] = current[k]
      const changedServices = new Set<ServiceId>()
      for (const k of dirtyKeys.value) {
        const serviceId = serviceOf(k) as ServiceId | null
        if (serviceId) changedServices.add(serviceId)
      }
      const payload = unflattenPayload(flat)
      await api.config.save(payload as Record<string, unknown>)
      // 重新拉取以同步后端规范化后的真实值（如 phantom 占位符等）
      await loadConfig()
      for (const serviceId of changedServices) {
        if (services[serviceId]?.source === 'edit') {
          setServiceState(serviceId, { status: 'idle', source: 'auto' })
        }
      }
      lastSavedAt.value = Date.now()
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    } finally {
      saving.value = false
    }
  }

  function discard(): void {
    for (const k of Object.keys(current)) delete current[k]
    const cloned: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(original)) {
      if (Array.isArray(v)) cloned[k] = v.slice()
      else cloned[k] = v
    }
    Object.assign(current, cloned)
  }

  function setField(id: string, value: unknown): void {
    if (sameFieldValue(current[id], value)) return
    current[id] = value
    const serviceId = serviceOf(id) as ServiceId | null
    if (serviceId) setServiceState(serviceId, { status: 'idle', source: 'edit' })
  }

  function setActiveService(id: ServiceId): void {
    activeService.value = id
  }

  function setServiceState(id: ServiceId, s: ServiceState): void {
    services[id] = {
      ...s,
      source: s.source ?? 'manual',
      ts: s.ts ?? Date.now(),
    }
    if (s.status !== 'loading') saveStoredServiceStates(services)
  }

  // ----- composite -----

  const offRefresh = appStore.onRefresh(() => {
    if (isDirty.value || saving.value) return
    void loadConfig()
  })

  function dispose(): void {
    offRefresh()
  }

  function getConfigSnapshot(): Record<string, unknown> {
    return JSON.parse(JSON.stringify(current))
  }

  function applyImportedConfig(raw: Record<string, unknown>): void {
    for (const [key, val] of Object.entries(raw)) {
      if (key in current) {
        ;(current as Record<string, unknown>)[key] = val
      }
    }
  }

  async function probeAll(): Promise<void> {
    const probes: Array<{ id: ServiceId; fn: () => Promise<unknown> }> = [
      { id: 'cloud115', fn: () => api.tests.cloud115() },
      { id: 'forward', fn: () => api.tests.mediahelp() },
      { id: 'notifier', fn: () => api.tests.notifier() },
      { id: 'webhook', fn: () => api.tests.webhook() },
    ]
    await Promise.allSettled(
      probes.map(async ({ id, fn }) => {
        if (services[id]?.status === 'ok' && services[id]?.source === 'manual') return
        setServiceState(id, { status: 'loading', source: 'auto' })
        try {
          const r = (await fn()) as { ok?: boolean; message?: string }
          setServiceState(id, {
            status: isProbeSuccess(r) ? 'ok' : 'err',
            message: r?.message,
            source: 'auto',
          })
        } catch (err: unknown) {
          setServiceState(id, {
            status: 'err',
            message: err instanceof Error ? err.message : String(err),
            source: 'auto',
          })
        }
      }),
    )
  }

  return {
    ready,
    loading,
    saving,
    error,
    lastSavedAt,
    original,
    current,
    services,
    activeService,
    dirtyKeys,
    dirtyCount,
    dirtyByServiceMap,
    isDirty,
    // actions
    loadConfig,
    saveConfig,
    discard,
    setField,
    setActiveService,
    setServiceState,
    getConfigSnapshot,
    applyImportedConfig,
    probeAll,
    dispose,
    api,
  }
})
