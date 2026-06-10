// features/config/store.ts —— admin_config 全局状态
// 分区：configData（original/current）/ services（连接状态）/ active service。

import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError } from '@/api/errors'
import { useConfigApi, type ServiceId, type ServiceState } from './api'
import { diffKeys, dirtyByService } from './utils'
import { flattenConfig, normalizeListFields, unflattenPayload } from './fieldRegistry'

function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}
function isAbort(err: unknown): boolean {
  return err instanceof AbortError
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
      const payload = unflattenPayload(flat)
      await api.config.save(payload as Record<string, unknown>)
      // 重新拉取以同步后端规范化后的真实值（如 phantom 占位符等）
      await loadConfig()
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
    current[id] = value
  }

  function setActiveService(id: ServiceId): void {
    activeService.value = id
  }

  function setServiceState(id: ServiceId, s: ServiceState): void {
    services[id] = { ...s, ts: s.ts ?? Date.now() }
  }

  // ----- composite -----

  const offRefresh = appStore.onRefresh(() => {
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
        services[id] = { status: 'loading' }
        try {
          const r = (await fn()) as { ok?: boolean; message?: string }
          services[id] = { status: r?.ok ? 'ok' : 'err', message: r?.message, ts: Date.now() }
        } catch (err: unknown) {
          services[id] = {
            status: 'err',
            message: err instanceof Error ? err.message : String(err),
            ts: Date.now(),
          }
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
