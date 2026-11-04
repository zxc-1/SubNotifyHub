// config store 单元测试
// Mock 策略：vi.mock useConfigApi / useAppStore，隔离 API 与全局状态

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { AbortError, ApiError } from '@/api/errors'
import type { ConfigApi, ServiceState } from '@/features/config/api'

// ============ Mock 工厂 ============

const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn<(fn: () => void) => () => void>(() => vi.fn())

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: mockMarkSynced,
    onRefresh: mockOnRefresh,
  }),
}))

// 构造可控的 mock API
function createMockApi(): {
  api: ConfigApi
  mocks: {
    configLoad: ReturnType<typeof vi.fn>
    configSave: ReturnType<typeof vi.fn>
    testsCloud115: ReturnType<typeof vi.fn>
    testsMediahelp: ReturnType<typeof vi.fn>
    testsNotifier: ReturnType<typeof vi.fn>
    testsWebhook: ReturnType<typeof vi.fn>
    deadletterList: ReturnType<typeof vi.fn>
  }
} {
  const mocks = {
    configLoad: vi.fn(),
    configSave: vi.fn(),
    testsCloud115: vi.fn(),
    testsMediahelp: vi.fn(),
    testsNotifier: vi.fn(),
    testsWebhook: vi.fn(),
    deadletterList: vi.fn(),
  }
  const api: ConfigApi = {
    config: {
      load: mocks.configLoad,
      save: mocks.configSave,
    },
    tests: {
      emby: vi.fn(),
      tmdb: vi.fn(),
      cloud115: mocks.testsCloud115,
      mediahelp: mocks.testsMediahelp,
      telegram: vi.fn(),
      notifier: mocks.testsNotifier,
      webhook: mocks.testsWebhook,
    },
    cloud115: {
      startQr: vi.fn(),
      pollQr: vi.fn(),
      pollQrRaw: vi.fn(),
      downpath: vi.fn(),
      syncFromMediahelp: vi.fn(),
    },
    hdhive: {
      runCheckin: vi.fn(),
      startCheckinAll: vi.fn(),
      checkinJob: vi.fn(),
    },
    deadletters: {
      list: mocks.deadletterList,
      replay: vi.fn(),
      dismiss: vi.fn(),
    },
    migration: {
      export: vi.fn(),
      import: vi.fn(),
    },
  }
  return { api, mocks }
}

let currentMockApi: ReturnType<typeof createMockApi>

vi.mock('@/features/config/api', () => ({
  useConfigApi: () => currentMockApi.api,
}))

// ============ 测试主体 ============

describe('useConfigStore', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    currentMockApi = createMockApi()
    mockMarkSynced.mockClear()
    mockOnRefresh.mockClear()
    mockOnRefresh.mockReturnValue(vi.fn())
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  // 延迟导入，确保 mock 已就位
  async function getStore() {
    const { useConfigStore } = await import('@/features/config/store')
    return useConfigStore()
  }

  // ============ loadConfig ============

  describe('loadConfig', () => {
    it('正常加载：填充 original/current、标记 ready、调用 markSynced', async () => {
      const cfg = {
        settings: { emby_base_url: 'http://emby.local', emby_api_key: 'key123' },
        notifier: { notifier_types: ['telegram'] },
      }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      expect(store.ready).toBe(true)
      expect(store.loading).toBe(false)
      expect(store.error).toBeNull()
      // 扁平化后字段应存在
      expect(store.original['settings_emby_base_url']).toBe('http://emby.local')
      expect(store.current['settings_emby_base_url']).toBe('http://emby.local')
      expect(store.current['notifier_notifier_types']).toEqual(['telegram'])
      expect(mockMarkSynced).toHaveBeenCalled()
    })

    it('加载错误：设置 error 字段', async () => {
      currentMockApi.mocks.configLoad.mockRejectedValue(new Error('网络异常'))

      const store = await getStore()
      await store.loadConfig()

      expect(store.error).toBe('网络异常')
      expect(store.loading).toBe(false)
      expect(store.ready).toBe(false)
    })

    it('AbortError 被忽略：不设置 error', async () => {
      currentMockApi.mocks.configLoad.mockRejectedValue(new AbortError('cancelled'))

      const store = await getStore()
      await store.loadConfig()

      expect(store.error).toBeNull()
      expect(store.loading).toBe(false)
    })

    it('list 字段归一化为数组', async () => {
      const cfg = {
        notifier: { notifier_types: 'telegram,bark' }, // 后端可能返回字符串
      }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      // normalizeListFields 应将字符串拆为数组
      expect(store.current['notifier_notifier_types']).toEqual(['telegram', 'bark'])
    })
  })

  // ============ saveConfig ============

  describe('saveConfig', () => {
    it('无 dirty 时直接返回 ok', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: {} })

      const store = await getStore()
      await store.loadConfig()

      const result = await store.saveConfig()

      expect(result.ok).toBe(true)
      expect(currentMockApi.mocks.configSave).not.toHaveBeenCalled()
    })

    it('收集 dirty 字段、unflatten 为嵌套结构、保存成功后重新加载', async () => {
      const cfg = {
        settings: { emby_base_url: 'http://old.local' },
      }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      // 修改字段
      store.setField('settings_emby_base_url', 'http://new.local')
      expect(store.isDirty).toBe(true)
      expect(store.dirtyCount).toBe(1)

      currentMockApi.mocks.configSave.mockResolvedValue({})
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { emby_base_url: 'http://new.local' } },
      })

      const result = await store.saveConfig()

      expect(result.ok).toBe(true)
      expect(currentMockApi.mocks.configSave).toHaveBeenCalledWith({
        settings: { emby_base_url: 'http://new.local' },
      })
      // 保存后重新加载
      expect(currentMockApi.mocks.configLoad).toHaveBeenCalledTimes(2)
      expect(store.isDirty).toBe(false)
    })

    it('把后端返回的 restart_required_keys 交给调用方', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { hdhive: { checkin_enabled: false } },
      })

      const store = await getStore()
      await store.loadConfig()
      store.setField('hdhive_checkin_enabled', true)

      currentMockApi.mocks.configSave.mockResolvedValue({
        flash: { title: '已保存', body: '配置已保存（更新 1 项）' },
        restart_required_keys: ['HDHIVE_CHECKIN_ENABLED'],
      })
      const result = await store.saveConfig()

      expect(result.ok).toBe(true)
      expect(result.restartKeys).toEqual(['HDHIVE_CHECKIN_ENABLED'])
    })

    it('保存失败返回 ok=false 和 detail', async () => {
      const cfg = { settings: { emby_base_url: 'http://old.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      store.setField('settings_emby_base_url', 'http://new.local')

      currentMockApi.mocks.configSave.mockRejectedValue(new Error('保存失败'))

      const result = await store.saveConfig()

      expect(result.ok).toBe(false)
      expect(result.detail).toBe('保存失败')
      expect(store.saving).toBe(false)
    })

    it('saving 期间不重复保存', async () => {
      const cfg = { settings: { emby_base_url: 'http://old.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      store.setField('settings_emby_base_url', 'http://new.local')

      // 模拟慢保存
      currentMockApi.mocks.configSave.mockImplementation(
        () => new Promise((resolve) => setTimeout(resolve, 100)),
      )

      const p1 = store.saveConfig()
      const p2 = store.saveConfig() // 第二次调用应直接返回

      const [r1, r2] = await Promise.all([p1, p2])

      expect(r1.ok).toBe(true)
      expect(r2.ok).toBe(true)
      // 只调用一次 save
      expect(currentMockApi.mocks.configSave).toHaveBeenCalledTimes(1)
    })

    it('保存服务配置变更成功后清掉该服务旧的手动连通快照', async () => {
      const cfg = { settings: { emby_base_url: 'http://old.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()
      store.setServiceState('emby', { status: 'ok', latency_ms: 88, message: '连接成功' })
      store.setField('settings_emby_base_url', 'http://new.local')

      currentMockApi.mocks.configSave.mockResolvedValue({})
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { emby_base_url: 'http://new.local' } },
      })

      const result = await store.saveConfig()

      expect(result.ok).toBe(true)
      expect(store.services.emby.status).toBe('idle')

      setActivePinia(createPinia())
      currentMockApi = createMockApi()
      const reloadedStore = await getStore()

      expect(reloadedStore.services.emby.status).toBe('idle')
      expect(reloadedStore.services.emby.message).toBeUndefined()
    })

    it('开了信任代理头但没有可信代理 IP 时，Webhook 侧栏状态为 warn', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: {
          settings: {
            webhook_secret: '***',
            webhook_allowed_ips: ['10.0.0.0/8'],
            webhook_trust_proxy: true,
            webhook_trusted_proxy_ips: [],
          },
        },
      })

      const store = await getStore()
      await store.loadConfig()

      expect(store.services.webhook.status).toBe('warn')
      expect(store.services.webhook.message).toContain('可信代理')
    })

    it('保存 Webhook Secret 后立即按配置自检点亮，不停留未测试灰态', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { webhook_secret: '', webhook_allowed_ips: [] } },
      })

      const store = await getStore()
      await store.loadConfig()
      store.setField('settings_webhook_secret', 'new-secret')

      currentMockApi.mocks.configSave.mockResolvedValue({})
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { webhook_secret: '***', webhook_allowed_ips: [] } },
      })

      const result = await store.saveConfig()

      expect(result.ok).toBe(true)
      expect(store.services.webhook.status).toBe('ok')
      expect(store.services.webhook.source).toBe('auto')
      expect(store.services.webhook.message).toContain('Secret 已配')
    })
  })

  // ============ 字段校验与保存报错 ============

  describe('field checks', () => {
    // 后端 save_unified_config 拒绝某个字段时回 {ok:false, detail:'invalid config value: <group>.<field>'}，
    // 信封中间件转成 {success:false, error:{code:'HTTP_ERROR', message: detail}}，ApiClient 抛 ApiError。
    function rejectField(path: string) {
      currentMockApi.mocks.configSave.mockRejectedValue(
        new ApiError(`invalid config value: ${path}`, 400, 'HTTP_ERROR'),
      )
    }

    it('后端拒绝某个字段：换成页面上的叫法，并给出字段 id', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { hdhive: { checkin_cron: '5 9 * * *' } },
      })
      const store = await getStore()
      await store.loadConfig()
      store.registerFieldCheck({
        ids: ['hdhive_checkin_cron'],
        label: 'Cron 表达式',
        error: () => '',
      })
      store.setField('hdhive_checkin_cron', '99 9 * * *')
      rejectField('hdhive.checkin_cron')

      const result = await store.saveConfig()

      expect(result).toEqual({
        ok: false,
        detail: '「HDHive」里的「Cron 表达式」值无效',
        fieldId: 'hdhive_checkin_cron',
      })
    })

    it('两个字段共用一条校验时，后端点名任一个都用这条校验的名字', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: {
          hdhive: { checkin_random_window_start: '08:00', checkin_random_window_end: '22:00' },
        },
      })
      const store = await getStore()
      await store.loadConfig()
      store.registerFieldCheck({
        ids: ['hdhive_checkin_random_window_start', 'hdhive_checkin_random_window_end'],
        label: '时间窗口',
        error: () => '',
      })
      store.setField('hdhive_checkin_random_window_end', '07:00')
      rejectField('hdhive.checkin_random_window_start')

      const result = await store.saveConfig()

      expect(result.detail).toBe('「HDHive」里的「时间窗口」值无效')
      expect(result.fieldId).toBe('hdhive_checkin_random_window_start')
    })

    it('没在页面上登记过的字段：用后端的字段名', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { forward: { rex_session_ttl_days: 30 } },
      })
      const store = await getStore()
      await store.loadConfig()
      store.setField('forward_rex_session_ttl_days', 400)
      rejectField('forward.rex_session_ttl_days')

      const result = await store.saveConfig()

      expect(result.detail).toBe('「Forward / Rex 订阅桥」里的「rex_session_ttl_days」值无效')
      expect(result.fieldId).toBe('forward_rex_session_ttl_days')
    })

    it('其它保存失败原样返回，不带字段', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { emby_base_url: 'http://old.local' } },
      })
      const store = await getStore()
      await store.loadConfig()
      store.setField('settings_emby_base_url', 'http://new.local')
      currentMockApi.mocks.configSave.mockRejectedValue(
        new ApiError('写入配置失败: update_env_file returned false', 400, 'HTTP_ERROR'),
      )

      const result = await store.saveConfig()

      expect(result).toEqual({ ok: false, detail: '写入配置失败: update_env_file returned false' })
    })

    it('改过的字段还有错：列进 fieldIssues，保存直接拦下、不发请求', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { forward: { rex_session_ttl_days: 30 } },
      })
      const store = await getStore()
      await store.loadConfig()
      store.registerFieldCheck({
        ids: ['forward_rex_session_ttl_days'],
        label: 'Rex 会话有效期',
        error: () =>
          Number(store.current.forward_rex_session_ttl_days) > 365
            ? '不能大于 365，保存会失败'
            : '',
      })
      expect(store.fieldIssues).toEqual([])

      store.setField('forward_rex_session_ttl_days', 400)

      expect(store.fieldIssues).toEqual([
        {
          id: 'forward_rex_session_ttl_days',
          ids: ['forward_rex_session_ttl_days'],
          service: 'forward',
          label: 'Rex 会话有效期',
          message: '不能大于 365，保存会失败',
          text: '「Forward / Rex 订阅桥」里的「Rex 会话有效期」：不能大于 365，保存会失败',
        },
      ])
      const result = await store.saveConfig()
      expect(result).toEqual({
        ok: false,
        detail: '「Forward / Rex 订阅桥」里的「Rex 会话有效期」：不能大于 365，保存会失败',
        fieldId: 'forward_rex_session_ttl_days',
      })
      expect(currentMockApi.mocks.configSave).not.toHaveBeenCalled()
      expect(store.saving).toBe(false)

      store.setField('forward_rex_session_ttl_days', 90)
      expect(store.fieldIssues).toEqual([])
    })

    it('没改过的字段有错不拦保存：后端只校验提交的字段', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: {
          forward: { rex_session_ttl_days: 400 },
          settings: { emby_base_url: 'http://old.local' },
        },
      })
      const store = await getStore()
      await store.loadConfig()
      store.registerFieldCheck({
        ids: ['forward_rex_session_ttl_days'],
        label: 'Rex 会话有效期',
        error: () => '不能大于 365，保存会失败',
      })
      store.setField('settings_emby_base_url', 'http://new.local')
      currentMockApi.mocks.configSave.mockResolvedValue({})

      expect(store.fieldIssues).toEqual([])
      expect((await store.saveConfig()).ok).toBe(true)
      expect(currentMockApi.mocks.configSave).toHaveBeenCalledWith({
        settings: { emby_base_url: 'http://new.local' },
      })
    })

    it('两个字段共用一条校验：只算一项，定位到改过的那个字段', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: {
          hdhive: { checkin_random_window_start: '08:00', checkin_random_window_end: '22:00' },
        },
      })
      const store = await getStore()
      await store.loadConfig()
      store.registerFieldCheck({
        ids: ['hdhive_checkin_random_window_start', 'hdhive_checkin_random_window_end'],
        label: '时间窗口',
        error: () =>
          String(store.current.hdhive_checkin_random_window_start) <
          String(store.current.hdhive_checkin_random_window_end)
            ? ''
            : '开始时间必须早于结束时间',
      })

      store.setField('hdhive_checkin_random_window_end', '07:00')
      expect(store.fieldIssues.map((i) => i.id)).toEqual(['hdhive_checkin_random_window_end'])

      store.setField('hdhive_checkin_random_window_start', '09:00')
      expect(store.fieldIssues.map((i) => i.id)).toEqual(['hdhive_checkin_random_window_start'])
    })

    it('当前面板的问题排在前面，其余按左侧服务列表的顺序', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: {} })
      const store = await getStore()
      await store.loadConfig()
      const broken = (id: string, label: string) =>
        store.registerFieldCheck({ ids: [id], label, error: () => '无效' })
      broken('hdhive_checkin_cron', 'Cron 表达式')
      broken('forward_rex_session_ttl_days', 'Rex 会话有效期')
      broken('settings_webhook_allowed_ips', '允许的来源 IP')
      store.setField('hdhive_checkin_cron', 'x')
      store.setField('forward_rex_session_ttl_days', 0)
      store.setField('settings_webhook_allowed_ips', ['bad'])

      expect(store.fieldIssues.map((i) => i.service)).toEqual(['webhook', 'forward', 'hdhive'])
      store.setActiveService('forward')
      expect(store.fieldIssues.map((i) => i.service)).toEqual(['forward', 'webhook', 'hdhive'])
    })

    it('同一个字段重新登记（面板重新打开）时替换旧的校验', async () => {
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: {} })
      const store = await getStore()
      await store.loadConfig()
      store.registerFieldCheck({
        ids: ['hdhive_checkin_cron'],
        label: 'Cron 表达式',
        error: () => '旧',
      })
      store.registerFieldCheck({
        ids: ['hdhive_checkin_cron'],
        label: 'Cron 表达式',
        error: () => '新',
      })
      store.setField('hdhive_checkin_cron', 'x')

      expect(store.fieldIssues.map((i) => i.message)).toEqual(['新'])
    })
  })

  // ============ discard ============

  describe('discard', () => {
    it('重置 current 到 original', async () => {
      const cfg = { settings: { emby_base_url: 'http://original.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      store.setField('settings_emby_base_url', 'http://modified.local')
      expect(store.isDirty).toBe(true)

      store.discard()

      expect(store.current['settings_emby_base_url']).toBe('http://original.local')
      expect(store.isDirty).toBe(false)
    })

    it('数组字段深拷贝，避免共享引用', async () => {
      const cfg = { notifier: { notifier_types: ['telegram'] } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      // 修改 current 数组
      ;(store.current['notifier_notifier_types'] as string[]).push('bark')
      expect(store.isDirty).toBe(true)

      store.discard()

      // discard 后 current 应为新数组，不影响 original
      expect(store.current['notifier_notifier_types']).toEqual(['telegram'])
      expect(store.original['notifier_notifier_types']).toEqual(['telegram'])
      expect(store.current['notifier_notifier_types']).not.toBe(
        store.original['notifier_notifier_types'],
      )
    })
  })

  // ============ setField ============

  describe('setField', () => {
    it('设置字段值', async () => {
      const store = await getStore()
      store.setField('settings_emby_base_url', 'http://test.local')

      expect(store.current['settings_emby_base_url']).toBe('http://test.local')
    })

    it('相关配置变化后清除该服务的旧连接状态', async () => {
      const store = await getStore()
      store.setServiceState('emby', { status: 'ok', latency_ms: 88, message: '连接成功' })

      store.setField('settings_emby_base_url', 'http://changed.local')

      expect(store.services.emby.status).toBe('idle')
      expect(store.services.emby.message).toBeUndefined()
    })

    it('字段值没有变化时不清除该服务的已连接状态', async () => {
      const cfg = { settings: { emby_base_url: 'http://saved.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()
      store.setServiceState('emby', { status: 'ok', latency_ms: 88, message: '连接成功' })

      store.setField('settings_emby_base_url', 'http://saved.local')

      expect(store.isDirty).toBe(false)
      expect(store.services.emby.status).toBe('ok')
      expect(store.services.emby.message).toBe('连接成功')
    })

    it('设置后触发 dirty 检测', async () => {
      const cfg = { settings: { emby_base_url: 'http://old.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      expect(store.isDirty).toBe(false)

      store.setField('settings_emby_base_url', 'http://new.local')

      expect(store.isDirty).toBe(true)
      expect(store.dirtyCount).toBe(1)
      expect(store.dirtyKeys).toContain('settings_emby_base_url')
    })
  })

  // ============ setActiveService ============

  describe('setActiveService', () => {
    it('切换活跃服务', async () => {
      const store = await getStore()

      expect(store.activeService).toBe('emby')

      store.setActiveService('telegram')

      expect(store.activeService).toBe('telegram')
    })
  })

  // ============ setServiceState ============

  describe('setServiceState', () => {
    it('更新服务连接状态', async () => {
      const store = await getStore()

      const state: ServiceState = { status: 'ok', latency_ms: 123, message: '连接成功' }
      store.setServiceState('emby', state)

      expect(store.services.emby.status).toBe('ok')
      expect(store.services.emby.latency_ms).toBe(123)
      expect(store.services.emby.message).toBe('连接成功')
      expect(store.services.emby.ts).toBeDefined()
    })

    it('自动添加 ts 时间戳', async () => {
      const store = await getStore()

      const state: ServiceState = { status: 'err', message: '连接失败' }
      const before = Date.now()
      store.setServiceState('cloud115', state)
      const after = Date.now()

      expect(store.services.cloud115.ts).toBeGreaterThanOrEqual(before)
      expect(store.services.cloud115.ts).toBeLessThanOrEqual(after)
    })

    it('刷新重建 store 后保留最近一次连接成功状态', async () => {
      const firstStore = await getStore()
      firstStore.setServiceState('emby', { status: 'ok', latency_ms: 88, message: '连接成功' })

      setActivePinia(createPinia())
      currentMockApi = createMockApi()
      const reloadedStore = await getStore()

      expect(reloadedStore.services.emby.status).toBe('ok')
      expect(reloadedStore.services.emby.latency_ms).toBe(88)
      expect(reloadedStore.services.emby.message).toBe('连接成功')
      expect(reloadedStore.services.tmdb.status).toBe('idle')
    })

    it('刷新重建 store 时不恢复没有测试入口服务的旧成功快照', async () => {
      localStorage.setItem(
        'subnotifyhub:config-service-status:v1',
        JSON.stringify({
          emby: { status: 'ok', latency_ms: 88, message: '连接成功', source: 'manual' },
          rapid: { status: 'ok', message: '旧缓存误亮', source: 'manual' },
          hdhive: { status: 'ok', message: '旧缓存误亮', source: 'manual' },
        }),
      )

      const store = await getStore()

      expect(store.services.emby.status).toBe('ok')
      expect(store.services.rapid.status).toBe('idle')
      expect(store.services.hdhive.status).toBe('idle')
    })

    it('TMDB 有了测试接口：手动测试成功后刷新也保留', async () => {
      const firstStore = await getStore()
      firstStore.setServiceState('tmdb', {
        status: 'ok',
        latency_ms: 120,
        message: 'TMDB 已接受这个 v3 API Key',
      })

      setActivePinia(createPinia())
      currentMockApi = createMockApi()
      const reloadedStore = await getStore()

      expect(reloadedStore.services.tmdb.status).toBe('ok')
      expect(reloadedStore.services.tmdb.message).toBe('TMDB 已接受这个 v3 API Key')
    })

    it('loading 中间态不覆盖本地已连接快照', async () => {
      const firstStore = await getStore()
      firstStore.setServiceState('cloud115', { status: 'ok', latency_ms: 66, message: '已连通' })
      firstStore.setServiceState('cloud115', { status: 'loading' })

      setActivePinia(createPinia())
      currentMockApi = createMockApi()
      const reloadedStore = await getStore()

      expect(reloadedStore.services.cloud115.status).toBe('ok')
      expect(reloadedStore.services.cloud115.message).toBe('已连通')
    })

    it('配置变更后重新手动测试成功会恢复为手动状态', async () => {
      const store = await getStore()
      store.setField('cloud115_cookie', 'cookie-1')
      expect(store.services.cloud115.source).toBe('edit')

      store.setServiceState('cloud115', { status: 'loading' })
      store.setServiceState('cloud115', { status: 'ok', message: '手动重测成功' })

      expect(store.services.cloud115.status).toBe('ok')
      expect(store.services.cloud115.source).toBe('manual')
    })

    it('未保存编辑只临时置灰，不覆盖刷新可恢复的手动连通状态', async () => {
      const cfg = { settings: { emby_base_url: 'http://saved.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()
      store.setServiceState('emby', { status: 'ok', latency_ms: 88, message: '连接成功' })

      store.setField('settings_emby_base_url', 'http://edited.local')

      expect(store.services.emby.status).toBe('idle')
      expect(store.services.emby.source).toBe('edit')

      setActivePinia(createPinia())
      currentMockApi = createMockApi()
      const reloadedStore = await getStore()

      expect(reloadedStore.services.emby.status).toBe('ok')
      expect(reloadedStore.services.emby.message).toBe('连接成功')
      expect(reloadedStore.services.emby.source).toBe('manual')
    })

    it('其它服务持久化状态时保留未保存编辑服务的旧手动连通快照', async () => {
      const cfg = { settings: { emby_base_url: 'http://saved.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()
      store.setServiceState('emby', { status: 'ok', latency_ms: 88, message: '连接成功' })
      store.setField('settings_emby_base_url', 'http://edited.local')

      store.setServiceState('webhook', { status: 'ok', message: '自检通过' })

      setActivePinia(createPinia())
      currentMockApi = createMockApi()
      const reloadedStore = await getStore()

      expect(reloadedStore.services.emby.status).toBe('ok')
      expect(reloadedStore.services.emby.message).toBe('连接成功')
      expect(reloadedStore.services.webhook.status).toBe('ok')
      expect(reloadedStore.services.webhook.message).toBe('自检通过')
    })
  })

  // ============ probeAll ============

  describe('probeAll', () => {
    it('并行探测所有服务', async () => {
      currentMockApi.mocks.testsCloud115.mockResolvedValue({ ok: true, message: 'ok' })
      currentMockApi.mocks.testsMediahelp.mockResolvedValue({ ok: true, message: 'ok' })
      currentMockApi.mocks.testsNotifier.mockResolvedValue({ ok: true, message: 'ok' })
      currentMockApi.mocks.testsWebhook.mockResolvedValue({ ok: true, message: 'ok' })

      const store = await getStore()
      await store.probeAll()

      expect(currentMockApi.mocks.testsCloud115).toHaveBeenCalled()
      expect(currentMockApi.mocks.testsMediahelp).toHaveBeenCalled()
      expect(currentMockApi.mocks.testsNotifier).toHaveBeenCalled()
      expect(currentMockApi.mocks.testsWebhook).toHaveBeenCalled()

      expect(store.services.cloud115.status).toBe('ok')
      expect(store.services.forward.status).toBe('ok')
      expect(store.services.notifier.status).toBe('ok')
      expect(store.services.webhook.status).toBe('ok')
    })

    it('探测失败设置 err 状态', async () => {
      currentMockApi.mocks.testsCloud115.mockRejectedValue(new Error('连接超时'))
      currentMockApi.mocks.testsMediahelp.mockResolvedValue({ ok: false, message: '认证失败' })
      currentMockApi.mocks.testsNotifier.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsWebhook.mockResolvedValue({ ok: true })

      const store = await getStore()
      await store.probeAll()

      expect(store.services.cloud115.status).toBe('err')
      expect(store.services.cloud115.message).toBe('连接超时')

      expect(store.services.forward.status).toBe('err')
      expect(store.services.forward.message).toBe('认证失败')

      expect(store.services.notifier.status).toBe('ok')
      expect(store.services.webhook.status).toBe('ok')
    })

    it('探测期间设置 loading 状态', async () => {
      let resolveCloud115: (v: unknown) => void
      currentMockApi.mocks.testsCloud115.mockReturnValue(
        new Promise((resolve) => {
          resolveCloud115 = resolve
        }),
      )
      currentMockApi.mocks.testsMediahelp.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsNotifier.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsWebhook.mockResolvedValue({ ok: true })

      const store = await getStore()
      const probePromise = store.probeAll()

      // 探测开始后立即检查状态
      await new Promise((resolve) => setTimeout(resolve, 0))
      expect(store.services.cloud115.status).toBe('loading')

      resolveCloud115!({ ok: true })
      await probePromise

      expect(store.services.cloud115.status).toBe('ok')
    })

    it('后台批量探测不覆盖刷新恢复的已连接状态', async () => {
      currentMockApi.mocks.testsCloud115.mockRejectedValue(new Error('临时失败'))
      currentMockApi.mocks.testsMediahelp.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsNotifier.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsWebhook.mockResolvedValue({ ok: true })

      const firstStore = await getStore()
      firstStore.setServiceState('cloud115', { status: 'ok', latency_ms: 66, message: '手动连通' })

      setActivePinia(createPinia())
      currentMockApi = createMockApi()
      currentMockApi.mocks.testsCloud115.mockRejectedValue(new Error('临时失败'))
      currentMockApi.mocks.testsMediahelp.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsNotifier.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsWebhook.mockResolvedValue({ ok: true })
      const reloadedStore = await getStore()

      await reloadedStore.probeAll()

      expect(currentMockApi.mocks.testsCloud115).not.toHaveBeenCalled()
      expect(reloadedStore.services.cloud115.status).toBe('ok')
      expect(reloadedStore.services.cloud115.message).toBe('手动连通')
    })

    it('Webhook 自检接口被兼容层剥掉 ok 字段时仍按成功处理', async () => {
      currentMockApi.mocks.testsCloud115.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsMediahelp.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsNotifier.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsWebhook.mockResolvedValue({
        secret_set: true,
        allowed_ips_count: 0,
        issues: [],
      })

      const store = await getStore()
      await store.probeAll()

      expect(store.services.webhook.status).toBe('ok')
    })
  })

  // ============ 离开配置页时请求被取消 ============
  // main.ts 的路由守卫会 abortInflight：测试没等到结果，不是服务的结论。
  // 保存不会被取消（keepOnLeave），用例在 DirtyDock.test.ts 和 api.test.ts。

  describe('请求被路由切换取消', () => {
    const STATUS_KEY = 'subnotifyhub:config-service-status:v1'
    const earlier: ServiceState = {
      status: 'ok',
      latency_ms: 42,
      message: '连接成功',
      ts: 1,
      source: 'manual',
    }

    it('测试被取消：放回测试前的状态并照常保存，不记成失败', async () => {
      const store = await getStore()
      store.setServiceState('emby', earlier)
      const before = { ...store.services.emby }
      store.setServiceState('emby', { status: 'loading' })

      expect(store.restoreIfTestCancelled('emby', before, new AbortError())).toBe(true)

      expect(store.services.emby).toEqual(earlier)
      expect(JSON.parse(localStorage.getItem(STATUS_KEY) ?? '{}').emby).toEqual(earlier)
    })

    it('等待期间改过表单：保持「已修改，待测试」，不放回旧结果', async () => {
      const store = await getStore()
      store.setServiceState('emby', earlier)
      const before = { ...store.services.emby }
      store.setServiceState('emby', { status: 'loading' })
      store.setField('settings_emby_base_url', 'http://edited.local')

      expect(store.restoreIfTestCancelled('emby', before, new AbortError())).toBe(true)

      expect(store.services.emby).toMatchObject({ status: 'idle', source: 'edit' })
    })

    it('真正的失败不算取消：状态不动，交给面板记成失败', async () => {
      const store = await getStore()
      const before = { ...store.services.emby }
      store.setServiceState('emby', { status: 'loading' })

      expect(store.restoreIfTestCancelled('emby', before, new Error('连接超时'))).toBe(false)

      expect(store.services.emby.status).toBe('loading')
    })

    it('后台批量探测被取消：不记成失败，放回探测前的状态', async () => {
      currentMockApi.mocks.testsCloud115.mockRejectedValue(new AbortError())
      currentMockApi.mocks.testsMediahelp.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsNotifier.mockResolvedValue({ ok: true })
      currentMockApi.mocks.testsWebhook.mockResolvedValue({ ok: true })
      const store = await getStore()
      store.setServiceState('cloud115', { status: 'warn', message: 'Cookie 快过期了', ts: 1 })

      await store.probeAll()

      expect(store.services.cloud115).toMatchObject({ status: 'warn', message: 'Cookie 快过期了' })
      expect(JSON.parse(localStorage.getItem(STATUS_KEY) ?? '{}').cloud115).toMatchObject({
        status: 'warn',
      })
    })
  })

  // ============ computed: isDirty / dirtyCount / dirtyKeys ============

  describe('computed: dirty state', () => {
    it('isDirty 正确反映是否有变更', async () => {
      const cfg = { settings: { emby_base_url: 'http://old.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      expect(store.isDirty).toBe(false)

      store.setField('settings_emby_base_url', 'http://new.local')
      expect(store.isDirty).toBe(true)

      store.discard()
      expect(store.isDirty).toBe(false)
    })

    it('dirtyCount 统计变更字段数量', async () => {
      const cfg = {
        settings: { emby_base_url: 'http://old.local', emby_api_key: 'key123' },
      }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      expect(store.dirtyCount).toBe(0)

      store.setField('settings_emby_base_url', 'http://new.local')
      expect(store.dirtyCount).toBe(1)

      store.setField('settings_emby_api_key', 'newkey')
      expect(store.dirtyCount).toBe(2)
    })

    it('dirtyKeys 返回变更字段列表', async () => {
      const cfg = {
        settings: { emby_base_url: 'http://old.local' },
        notifier: { notifier_types: ['telegram'] },
      }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      store.setField('settings_emby_base_url', 'http://new.local')
      store.setField('notifier_notifier_types', ['telegram', 'bark'])

      expect(store.dirtyKeys).toContain('settings_emby_base_url')
      expect(store.dirtyKeys).toContain('notifier_notifier_types')
      expect(store.dirtyKeys).toHaveLength(2)
    })

    it('dirtyByServiceMap 按服务分组统计', async () => {
      const cfg = {
        settings: { emby_base_url: 'http://old.local', emby_api_key: 'key123' },
        telegram: { bot_token: 'token123' },
      }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      store.setField('settings_emby_base_url', 'http://new.local')
      store.setField('settings_emby_api_key', 'newkey')
      store.setField('telegram_bot_token', 'newtoken')

      const byService = store.dirtyByServiceMap

      expect(byService.get('emby')).toBe(2)
      expect(byService.get('telegram')).toBe(1)
    })
  })

  // ============ dispose ============

  describe('dispose', () => {
    it('调用 offRefresh 取消监听', async () => {
      const offFn = vi.fn()
      mockOnRefresh.mockReturnValue(offFn)

      const store = await getStore()
      store.dispose()

      expect(offFn).toHaveBeenCalled()
    })
  })

  // ============ appStore.onRefresh 集成 ============

  describe('onRefresh integration', () => {
    it('注册 onRefresh 回调', async () => {
      await getStore()
      expect(mockOnRefresh).toHaveBeenCalledWith(expect.any(Function))
    })

    it('triggerRefresh 触发 loadConfig', async () => {
      let refreshCb: (() => void) | undefined
      mockOnRefresh.mockImplementation((fn: () => void) => {
        refreshCb = fn
        return vi.fn()
      })

      currentMockApi.mocks.configLoad.mockResolvedValue({ config: {} })

      await getStore()

      // 模拟 appStore.triggerRefresh
      expect(refreshCb).toBeDefined()
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { emby_base_url: 'http://refreshed.local' } },
      })
      refreshCb!()

      await vi.waitFor(() => {
        expect(currentMockApi.mocks.configLoad).toHaveBeenCalled()
      })
    })

    it('有未保存改动时全局刷新不静默覆盖 current', async () => {
      let refreshCb: (() => void) | undefined
      mockOnRefresh.mockImplementation((fn: () => void) => {
        refreshCb = fn
        return vi.fn()
      })

      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { emby_base_url: 'http://saved.local' } },
      })

      const store = await getStore()
      await store.loadConfig()
      store.setField('settings_emby_base_url', 'http://edited.local')

      currentMockApi.mocks.configLoad.mockClear()
      currentMockApi.mocks.configLoad.mockResolvedValue({
        config: { settings: { emby_base_url: 'http://server-new.local' } },
      })
      refreshCb!()

      await new Promise((resolve) => setTimeout(resolve, 0))

      expect(currentMockApi.mocks.configLoad).not.toHaveBeenCalled()
      expect(store.current['settings_emby_base_url']).toBe('http://edited.local')
      expect(store.isDirty).toBe(true)
    })
  })

  // ============ getConfigSnapshot / applyImportedConfig ============

  describe('getConfigSnapshot / applyImportedConfig', () => {
    it('getConfigSnapshot 返回 current 的深拷贝', async () => {
      const cfg = { settings: { emby_base_url: 'http://test.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      const snapshot = store.getConfigSnapshot()

      expect(snapshot['settings_emby_base_url']).toBe('http://test.local')
      // 修改 snapshot 不影响 store
      snapshot['settings_emby_base_url'] = 'http://modified.local'
      expect(store.current['settings_emby_base_url']).toBe('http://test.local')
    })

    it('applyImportedConfig 应用导入的配置', async () => {
      const cfg = { settings: { emby_base_url: 'http://old.local', emby_api_key: 'oldkey' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      const imported = {
        settings_emby_base_url: 'http://imported.local',
        settings_emby_api_key: 'importedkey',
      }

      store.applyImportedConfig(imported)

      expect(store.current['settings_emby_base_url']).toBe('http://imported.local')
      expect(store.current['settings_emby_api_key']).toBe('importedkey')
      expect(store.isDirty).toBe(true)
    })

    it('applyImportedConfig 只应用已存在的字段', async () => {
      const cfg = { settings: { emby_base_url: 'http://old.local' } }
      currentMockApi.mocks.configLoad.mockResolvedValue({ config: cfg })

      const store = await getStore()
      await store.loadConfig()

      const imported = {
        settings_emby_base_url: 'http://imported.local',
        unknown_field: 'should_be_ignored',
      }

      store.applyImportedConfig(imported)

      expect(store.current['settings_emby_base_url']).toBe('http://imported.local')
      expect(store.current['unknown_field']).toBeUndefined()
    })
  })

  describe('refreshDeadletterPending', () => {
    it('读到待处理的死信条数', async () => {
      currentMockApi.mocks.deadletterList.mockResolvedValue({
        items: [],
        pending: 4,
        truncated: false,
      })

      const store = await getStore()
      await store.refreshDeadletterPending()

      expect(store.deadletterPending).toBe(4)
    })

    it('读不到：保持原来的数字，不抛错', async () => {
      currentMockApi.mocks.deadletterList.mockRejectedValue(new Error('网络异常'))

      const store = await getStore()
      store.deadletterPending = 2
      await expect(store.refreshDeadletterPending()).resolves.toBeUndefined()

      expect(store.deadletterPending).toBe(2)
    })
  })
})
