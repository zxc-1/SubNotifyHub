// features/config/store.ts —— admin_config 全局状态
// 分区：configData（original/current）/ services（连接状态）/ active service。

import { defineStore } from 'pinia'
import { computed, reactive, ref, shallowReactive, toRaw } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError } from '@/api/errors'
import {
  useConfigApi,
  type HdhiveCheckinItem,
  type ServiceFacts,
  type ServiceId,
  type ServiceState,
  type UnreadableSecret,
  type WebhookProxyHint,
} from './api'
import { diffKeys, dirtyByService, serviceOf } from './utils'
import {
  FIELD_REGISTRY,
  flattenConfig,
  normalizeListFields,
  serviceForFieldId,
  unflattenPayload,
} from './fieldRegistry'
import { fieldText, invalidFieldOf } from './saveErrors'

// 字段组件登记的「保存会被后端拒绝」的校验。ids 不止一个时（例如时间窗口的开始和结束）算一项。
// error 返回空串表示没问题。面板切走、字段卸载后登记仍保留：改过的值还会被提交。
// 所以 error 要按 store 里现在的值算：卸载后组件的 props 不再更新，不能从 props 取。
export interface FieldCheck {
  ids: string[]
  label: string
  error: () => string
}

export interface FieldIssue {
  // 第一个改过的字段：点提示时聚焦它
  id: string
  // 这项校验涉及的全部字段（如时间窗口的两端）：「恢复原值」一起恢复
  ids: string[]
  service: ServiceId | null
  label: string
  message: string
  text: string
}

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
  'tmdb',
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

const MAX_FACT_KEYS = 12
const MAX_FACT_TEXT = 200

// localStorage 里的内容不可信：只保留标量，限制键数和字符串长度。
function sanitizeFacts(value: unknown): ServiceFacts | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const out: ServiceFacts = {}
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    if (Object.keys(out).length >= MAX_FACT_KEYS) break
    if (typeof item === 'string') out[key] = item.slice(0, MAX_FACT_TEXT)
    else if (typeof item === 'number' && Number.isFinite(item)) out[key] = item
    else if (typeof item === 'boolean' || item === null) out[key] = item
  }
  return Object.keys(out).length ? out : undefined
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
  const facts = sanitizeFacts(raw.facts)
  if (facts) state.facts = facts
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
        ...(state.facts ? { facts: state.facts } : {}),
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

function isOn(value: unknown): boolean {
  return value === true || value === 'true' || value === 1 || value === '1'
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
  // 后端只在直连地址属于可信代理时才采用代理头；列表为空时这个开关不起作用。
  if (
    isOn(flat.settings_webhook_trust_proxy) &&
    countConfiguredList(flat.settings_webhook_trusted_proxy_ips) === 0
  ) {
    return {
      status: 'warn',
      message: '已信任代理头，但没有配置可信代理 IP：这个开关目前不起作用',
      source: 'auto',
    }
  }
  return { status: 'ok', message: summary, source: 'auto' }
}

// 手动签到结果由后端写进 KV（不在 .env 里），只需同步到页面显示。
// original 和 current 里同一个账号对象换成同一个新对象，按引用比较时不会被判为已修改；
// 用户已经改过的账号两边本来就是不同对象，各自打补丁后仍然保持「已修改」。
function patchCheckinResults(
  list: unknown,
  byUser: Map<string, HdhiveCheckinItem>,
  patched: Map<object, object>,
): unknown {
  if (!Array.isArray(list)) return list
  return list.map((account: unknown) => {
    if (!account || typeof account !== 'object') return account
    const raw = toRaw(account as object)
    const username = String((raw as { username?: unknown }).username ?? '')
    const result = byUser.get(username)
    if (!result) return raw
    const done = patched.get(raw)
    if (done) return done
    const next = {
      ...(raw as Record<string, unknown>),
      last_checkin: {
        kind: String(result.kind ?? ''),
        ok: result.ok === true,
        message: String(result.message ?? ''),
        description: String(result.description ?? ''),
        points: typeof result.points === 'number' ? result.points : null,
        ts: String(result.ts ?? '') || new Date().toISOString(),
      },
    }
    patched.set(raw, next)
    return next
  })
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

  // HDHive 面板正在跟的那一轮「全部签到」任务 ID：放在 store 里，切走再切回来的新面板才认得是同一轮。
  const hdhiveCheckinJobId = ref('')

  // .env 里解不开的密文（密钥文件丢了或对不上）：这些值在页面上是空的，横幅据此说明
  const unreadableSecrets = ref<UnreadableSecret[]>([])

  // 反向代理没配可信的观察：只读，不进 original/current，不参与「未保存」和提交
  const webhookProxyHint = ref<WebhookProxyHint | null>(null)

  // 没处理的通知死信条数：左侧「通知器」上显示，不用打开面板也看得到
  const deadletterPending = ref(0)

  async function refreshDeadletterPending(): Promise<void> {
    try {
      deadletterPending.value = Number((await api.deadletters.list())?.pending ?? 0)
    } catch {
      // 只是一个提醒数字：读不到就保持原样（初始 0 不显示），不影响配置页
    }
  }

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

  // ----- 字段校验 -----

  const fieldChecks = shallowReactive(new Map<string, FieldCheck>())

  function registerFieldCheck(check: FieldCheck): void {
    fieldChecks.set(check.ids.join(' '), check)
  }

  // 后端只校验提交的（改过的）字段，所以只有改过的字段里的错误才拦保存。
  // 当前面板的排在前面，其余按左侧服务列表的顺序。
  const fieldIssues = computed<FieldIssue[]>(() => {
    const dirty = new Set(dirtyKeys.value)
    const issues: FieldIssue[] = []
    for (const check of fieldChecks.values()) {
      const id = check.ids.find((x) => dirty.has(x))
      if (!id) continue
      const message = check.error()
      if (!message) continue
      const service = serviceForFieldId(id)
      issues.push({
        id,
        ids: check.ids.slice(),
        service,
        label: check.label,
        message,
        text: `${fieldText(service, check.label)}：${message}`,
      })
    }
    const rank = (s: ServiceId | null) =>
      s === activeService.value ? -1 : s ? SERVICE_IDS.indexOf(s) : SERVICE_IDS.length
    return issues.sort((a, b) => rank(a.service) - rank(b.service))
  })

  // 后端点名的字段在页面上叫什么：优先用字段组件登记的标签，没登记过就用后端的字段名
  function fieldLabel(id: string): string {
    for (const check of fieldChecks.values()) {
      if (check.ids.includes(id)) return check.label
    }
    return FIELD_REGISTRY[id]?.field ?? id
  }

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
      unreadableSecrets.value = Array.isArray(snap.unreadable_secrets)
        ? snap.unreadable_secrets
        : []
      const settings = cfg.settings as Record<string, unknown> | undefined
      const hint = settings?.webhook_proxy_hint as WebhookProxyHint | null | undefined
      webhookProxyHint.value = hint && typeof hint === 'object' && hint.peer ? hint : null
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

  // restartKeys：保存成功但不会马上生效的环境变量名（后端 restart_required_keys），文案见 restartNotice.ts
  // fieldId：保存失败是因为这个字段（前端已知的错误，或后端拒绝了它），界面据此切过去聚焦
  // 保存请求带 keepOnLeave，离开配置页不会被取消（见 api.ts config.save）
  async function saveConfig(): Promise<{
    ok: boolean
    detail?: string
    restartKeys?: string[]
    fieldId?: string
  }> {
    if (!isDirty.value || saving.value) return { ok: true }
    const blocking = fieldIssues.value[0]
    if (blocking) return { ok: false, detail: blocking.text, fieldId: blocking.id }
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
      const saved = await api.config.save(payload as Record<string, unknown>)
      const restartKeys = Array.isArray(saved?.restart_required_keys)
        ? saved.restart_required_keys.map(String)
        : []
      // 重新拉取以同步后端规范化后的真实值（如 phantom 占位符等）
      await loadConfig()
      for (const serviceId of changedServices) {
        if (services[serviceId]?.source === 'edit') {
          setServiceState(serviceId, { status: 'idle', source: 'auto' })
        }
      }
      lastSavedAt.value = Date.now()
      return { ok: true, restartKeys }
    } catch (err) {
      const detail = describeError(err)
      const fieldId = invalidFieldOf(detail)
      if (!fieldId) return { ok: false, detail }
      return {
        ok: false,
        detail: `${fieldText(serviceForFieldId(fieldId), fieldLabel(fieldId))}值无效`,
        fieldId,
      }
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

  // 「恢复原值」：只撤这几个字段的改动，其余未保存的改动不动
  function revertFields(ids: string[]): void {
    for (const id of ids) {
      if (!(id in original)) {
        delete current[id]
        continue
      }
      const v = original[id]
      current[id] = Array.isArray(v) ? v.slice() : v
    }
  }

  function setActiveService(id: ServiceId): void {
    activeService.value = id
  }

  function applyHdhiveCheckinResults(results: HdhiveCheckinItem[]): void {
    const byUser = new Map<string, HdhiveCheckinItem>()
    for (const r of results ?? []) {
      const username = String(r?.username ?? '')
      if (username) byUser.set(username, r)
    }
    if (!byUser.size) return
    const patched = new Map<object, object>()
    original.hdhive_accounts = patchCheckinResults(original.hdhive_accounts, byUser, patched)
    current.hdhive_accounts = patchCheckinResults(current.hdhive_accounts, byUser, patched)
  }

  function setServiceState(id: ServiceId, s: ServiceState): void {
    services[id] = {
      ...s,
      source: s.source ?? 'manual',
      ts: s.ts ?? Date.now(),
    }
    if (s.status !== 'loading') saveStoredServiceStates(services)
  }

  // 离开配置页时路由守卫会取消没完成的请求（main.ts abortInflight）。没等到结果不是服务的结论：
  // 原样放回测试前的状态，返回 true 让调用方别再记成失败。测试前的状态当初设置时已经存进
  // localStorage（loading 不存），所以只放回内存。等待期间改过表单时状态已是「已修改，待测试」，保持不动。
  function restoreIfTestCancelled(id: ServiceId, before: ServiceState, err: unknown): boolean {
    if (!isAbort(err)) return false
    if (services[id]?.status === 'loading') services[id] = { ...before }
    return true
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
        const before = { ...services[id] }
        setServiceState(id, { status: 'loading', source: 'auto' })
        try {
          const r = (await fn()) as { ok?: boolean; message?: string }
          setServiceState(id, {
            status: isProbeSuccess(r) ? 'ok' : 'err',
            message: r?.message,
            source: 'auto',
          })
        } catch (err: unknown) {
          if (restoreIfTestCancelled(id, before, err)) return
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
    hdhiveCheckinJobId,
    unreadableSecrets,
    webhookProxyHint,
    deadletterPending,
    dirtyKeys,
    dirtyCount,
    dirtyByServiceMap,
    isDirty,
    fieldIssues,
    // actions
    loadConfig,
    saveConfig,
    registerFieldCheck,
    discard,
    setField,
    revertFields,
    refreshDeadletterPending,
    setActiveService,
    applyHdhiveCheckinResults,
    setServiceState,
    restoreIfTestCancelled,
    getConfigSnapshot,
    applyImportedConfig,
    probeAll,
    dispose,
    api,
  }
})
