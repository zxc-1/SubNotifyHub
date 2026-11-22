// Hotlist store 单元测试
// Mock 策略：vi.mock useHotlistApi / useAppStore，隔离 API 与全局状态

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { AbortError, ApiError, TimeoutError } from '@/api/errors'
import type { HotlistApi, HotlistListPayload } from '@/features/hotlist/api'
import { reactive } from 'vue'
import { backfillRange } from '@/features/hotlist/hotlistView'

// ============ Mock 工厂 ============

const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn<(fn: () => void) => () => void>(() => vi.fn())

type WSHandler = (evt: {
  channel: string
  type: string
  data: Record<string, unknown>
  ts: number
}) => void

let wsSubscriptions: Map<string, WSHandler>
let wsState: { connected: boolean; degraded: boolean }
let wsDegradedHandlers: Set<(degraded: boolean) => void>

function resetWsMock(): void {
  wsSubscriptions = new Map()
  wsState = reactive({ connected: true, degraded: false })
  wsDegradedHandlers = new Set()
}

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: mockMarkSynced,
    onRefresh: mockOnRefresh,
  }),
}))

vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: wsState,
    subscribe: (channel: string, handler: WSHandler) => {
      wsSubscriptions.set(channel, handler)
      return () => {
        wsSubscriptions.delete(channel)
      }
    },
    unsubscribe: vi.fn(),
    onDegradedChange: (handler: (degraded: boolean) => void) => {
      wsDegradedHandlers.add(handler)
      return () => wsDegradedHandlers.delete(handler)
    },
  }),
}))

// 构造可控的 mock API
function createMockApi() {
  const mocks = {
    fetchList: vi.fn(),
    addSubscription: vi.fn(),
    deleteSubscription: vi.fn(),
    patchSubscription: vi.fn(),
    backfillNext: vi.fn(),
    fetchDefaultRules: vi.fn(),
    saveDefaultRules: vi.fn(),
  }
  const api: HotlistApi = {
    fetchList: mocks.fetchList,
    addSubscription: mocks.addSubscription,
    deleteSubscription: mocks.deleteSubscription,
    patchSubscription: mocks.patchSubscription,
    backfillNext: mocks.backfillNext,
    fetchDefaultRules: mocks.fetchDefaultRules,
    saveDefaultRules: mocks.saveDefaultRules,
  }
  return { api, mocks }
}

let currentMockApi: ReturnType<typeof createMockApi>

vi.mock('@/features/hotlist/api', () => ({
  useHotlistApi: () => currentMockApi.api,
}))

// ============ 工厂辅助 ============

function makeListPayload(overrides: Partial<HotlistListPayload> = {}): HotlistListPayload {
  return {
    builtins: [
      { key: 'movie_top250', title: '豆瓣电影 Top250' },
      { key: 'tv_hot', title: '热播剧集' },
    ],
    subscriptions: [{ chat_id: 123, list_key: 'movie_top250', mode: 'incremental' }],
    snapshots: {
      movie_top250: {
        list_key: 'movie_top250',
        list_title: '豆瓣电影 Top250',
        last_success_ts: 1700000000,
      },
    },
    ignores: {},
    pref_chat_id: 123,
    default_rules: { min_rating: 7.0 },
    ...overrides,
  }
}

// ============ 测试主体 ============

const { useHotlistStore } = await import('@/features/hotlist/store')

describe('useHotlistStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    currentMockApi = createMockApi()
    mockMarkSynced.mockClear()
    mockOnRefresh.mockClear()
    mockOnRefresh.mockReturnValue(vi.fn())
    resetWsMock()
  })

  // ============ loadList (loadSubscriptions / loadBuiltins / loadDefaults 合一) ============

  describe('loadList', () => {
    it('补抓确认读取服务端实际游标', () => {
      expect(backfillRange({ chat_id: 1, list_key: 'movie', backfill_cursor: 40, filters: { page_size: 20 } })).toEqual({ from: 41, to: 60 })
    })

    it('晚到的列表不能恢复已删除的订阅', async () => {
      let release!: (value: HotlistListPayload) => void
      currentMockApi.mocks.fetchList.mockReturnValueOnce(new Promise(resolve => { release = resolve }))
      currentMockApi.mocks.fetchList.mockResolvedValueOnce(makeListPayload({ subscriptions: [] }))
      const store = useHotlistStore()
      const old = store.loadList()
      await store.loadList()
      release(makeListPayload())
      await old
      expect(store.subs).toEqual([])
    })

    it('过期失败响应不能清除新请求的加载状态或显示旧错误', async () => {
      let rejectOld!: (error: Error) => void
      let resolveNew!: (value: HotlistListPayload) => void
      currentMockApi.mocks.fetchList.mockReturnValueOnce(new Promise((_resolve, reject) => { rejectOld = reject }))
      currentMockApi.mocks.fetchList.mockReturnValueOnce(new Promise(resolve => { resolveNew = resolve }))
      const store = useHotlistStore()
      const old = store.loadList()
      const latest = store.loadList()
      rejectOld(new Error('旧请求失败'))
      await old
      expect(store.loading).toBe(true)
      expect(store.error).toBeNull()
      resolveNew(makeListPayload())
      await latest
      expect(store.loading).toBe(false)
    })

    it('保存默认模板期间输入的评分继续保留为草稿', async () => {
      const store = useHotlistStore()
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())
      await store.loadList()
      let finish!: (value: { rules: { min_rating: number } }) => void
      currentMockApi.mocks.saveDefaultRules.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
      store.setDirtyField('min_rating', 9)
      const saving = store.saveDirty()
      store.setDirtyField('min_rating', 8)
      finish({ rules: { min_rating: 9 } })
      await saving
      expect(store.dirty.original.min_rating).toBe(9)
      expect(store.dirty.current.min_rating).toBe(8)
      expect(store.dirtyActive).toBe(true)
    })
    it('正常加载：填充 subs、builtins、snapshots、defaultRules', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())

      const store = useHotlistStore()
      await store.loadList()

      expect(store.subs).toHaveLength(1)
      expect(store.subs[0].list_key).toBe('movie_top250')
      expect(store.builtins).toHaveLength(2)
      expect(store.snapshots).toHaveProperty('movie_top250')
      expect(store.defaultRules).toEqual({ min_rating: 7.0 })
      expect(store.prefChatId).toBe(123)
      expect(store.ready).toBe(true)
      expect(store.loading).toBe(false)
      expect(store.error).toBeNull()
    })

    it('加载后调用 markSynced', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())

      const store = useHotlistStore()
      await store.loadList()

      expect(mockMarkSynced).toHaveBeenCalled()
    })

    it('初始化 dirty state（首次加载）', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 8 } }),
      )

      const store = useHotlistStore()
      await store.loadList()

      expect(store.dirty.initialized).toBe(true)
      expect(store.dirty.original).toEqual({ min_rating: 8 })
      expect(store.dirty.current).toEqual({ min_rating: 8 })
    })

    it('二次加载不覆盖 dirty state', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7 } }),
      )

      const store = useHotlistStore()
      await store.loadList()

      // 用户修改了 dirty.current
      store.setDirtyField('min_rating', 9)

      // 再次加载
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7.5 } }),
      )
      await store.loadList()

      // dirty 不被覆盖
      expect(store.dirty.current).toEqual({ min_rating: 9 })
    })

    it('加载错误：设置 error 字段', async () => {
      currentMockApi.mocks.fetchList.mockRejectedValue(new Error('网络异常'))

      const store = useHotlistStore()
      await store.loadList()

      expect(store.error).toBe('网络异常')
      expect(store.loading).toBe(false)
    })

    it('AbortError 被忽略：不设置 error', async () => {
      currentMockApi.mocks.fetchList.mockRejectedValue(new AbortError('cancelled'))

      const store = useHotlistStore()
      await store.loadList()

      expect(store.error).toBeNull()
      expect(store.loading).toBe(false)
    })

    it('degraded 模式设置 degradedDetail', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ degraded: true, detail: '部分数据不可用' }),
      )

      const store = useHotlistStore()
      await store.loadList()

      expect(store.degradedDetail).toBe('部分数据不可用')
    })

    it('WebSocket degraded 后定时刷新列表兜底，dispose 后停止', async () => {
      vi.useFakeTimers()
      try {
        currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())

        const store = useHotlistStore()
        await store.loadList()

        expect(wsSubscriptions.has('hotlist.snapshots')).toBe(true)
        currentMockApi.mocks.fetchList.mockClear()
        wsState.degraded = true
        wsDegradedHandlers.forEach((handler) => handler(true))

        await vi.waitFor(() => {
          expect(currentMockApi.mocks.fetchList).toHaveBeenCalledTimes(1)
        })

        await vi.advanceTimersByTimeAsync(15_000)
        expect(currentMockApi.mocks.fetchList).toHaveBeenCalledTimes(2)

        store.dispose()
        currentMockApi.mocks.fetchList.mockClear()
        await vi.advanceTimersByTimeAsync(30_000)
        expect(currentMockApi.mocks.fetchList).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    it('读取运行配置：轮询开关、自动建订阅开关、检查间隔', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ hotlist_enabled: false, auto_create_enabled: false, poll_interval_sec: 1800 }),
      )

      const store = useHotlistStore()
      await store.loadList()

      expect(store.hotlistEnabled).toBe(false)
      expect(store.autoCreateEnabled).toBe(false)
      expect(store.pollIntervalSec).toBe(1800)
    })

    it('旧后端没有运行配置字段：按后端缺省值（开 / 开 / 3600 秒）', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())

      const store = useHotlistStore()
      await store.loadList()

      expect(store.hotlistEnabled).toBe(true)
      expect(store.autoCreateEnabled).toBe(true)
      expect(store.pollIntervalSec).toBe(3600)
    })

    it('处理 ignore_counts 字段（兼容旧字段名）', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ ignores: undefined, ignore_counts: { '123::movie_top250': 5 } } as any), // eslint-disable-line @typescript-eslint/no-explicit-any
      )

      const store = useHotlistStore()
      await store.loadList()

      expect(store.ignoreCounts).toEqual({ '123::movie_top250': 5 })
    })
  })

  // ============ subscribe / unsubscribe ============

  describe('addSubscription / removeSubscription', () => {
    it('addSubscription 调用 API，把后端结果（是否已订阅过、带上当前前 N 名的处理结果）交给页面', async () => {
      const data = { already_subscribed: false, list_key: 'tv_hot', include_current: { start: 0, fetched: 10, created_ok: 2 } }
      currentMockApi.mocks.addSubscription.mockResolvedValue(data)

      const store = useHotlistStore()
      const result = await store.addSubscription({ chat_id: 123, list_key: 'tv_hot', include_current: 10 })

      expect(currentMockApi.mocks.addSubscription).toHaveBeenCalledWith({
        chat_id: 123,
        list_key: 'tv_hot',
        include_current: 10,
      })
      expect(result).toEqual({ ok: true, result: data })
    })

    it('addSubscription 超时单独标出：订阅可能已经建好，页面不能当失败让人重试', async () => {
      currentMockApi.mocks.addSubscription.mockRejectedValue(new TimeoutError())
      const store = useHotlistStore()
      const r = await store.addSubscription({ chat_id: 123, list_key: 'tv_hot', include_current: 10 })
      expect(r).toMatchObject({ ok: false, timeout: true })

      currentMockApi.mocks.addSubscription.mockRejectedValue(new ApiError('missing list_url', 400))
      const bad = await store.addSubscription({ chat_id: 123, list_key: '' })
      expect(bad).toEqual({ ok: false, detail: 'missing list_url' })
    })

    it('removeSubscription 调用 API', async () => {
      currentMockApi.mocks.deleteSubscription.mockResolvedValue({ ok: true })

      const store = useHotlistStore()
      const result = await store.removeSubscription(123, 'movie_top250')

      expect(currentMockApi.mocks.deleteSubscription).toHaveBeenCalledWith(123, 'movie_top250')
      expect(result).toEqual({ ok: true })
    })

    it('patchSubscription 调用 API', async () => {
      currentMockApi.mocks.patchSubscription.mockResolvedValue({ ok: true })

      const store = useHotlistStore()
      const r = await store.patchSubscription(123, 'movie_top250', { notify_new_items: false })

      expect(currentMockApi.mocks.patchSubscription).toHaveBeenCalledWith(123, 'movie_top250', {
        notify_new_items: false,
      })
      expect(r).toEqual({ ok: true, result: { ok: true } })
    })
  })

  // ============ backfillNext / applyRulesTo ============

  describe('backfillNext', () => {
    it('成功：带回这一页的补抓结果', async () => {
      const summary = { start: 20, page_size: 20, fetched: 20, created_ok: 3, created_fail: 0, skipped: 17, next_cursor: 40 }
      currentMockApi.mocks.backfillNext.mockResolvedValue(summary)

      const store = useHotlistStore()
      const r = await store.backfillNext(123, 'movie_top250')

      expect(currentMockApi.mocks.backfillNext).toHaveBeenCalledWith(123, 'movie_top250')
      expect(r).toEqual({ ok: true, result: summary })
    })

    it('超时：标记 timeout，与真正的失败区分开', async () => {
      currentMockApi.mocks.backfillNext.mockRejectedValue(new TimeoutError())

      const store = useHotlistStore()
      const r = await store.backfillNext(123, 'movie_top250')

      expect(r).toEqual({ ok: false, timeout: true })
    })

    it('后端拒绝：带回后端的原因', async () => {
      currentMockApi.mocks.backfillNext.mockRejectedValue(new ApiError('全局已关闭自动建订阅（HOTLIST_AUTO_CREATE_SUBS=false）', 409))

      const store = useHotlistStore()
      const r = await store.backfillNext(123, 'movie_top250')

      expect(r).toEqual({ ok: false, detail: '全局已关闭自动建订阅（HOTLIST_AUTO_CREATE_SUBS=false）' })
    })
  })

  describe('applyRulesTo', () => {
    it('批量按目标打开时版本与 generation 写回；409不中断其余且保留失败目标', async () => {
      const a = { chat_id: 123, list_key: 'movie_top250', rules_version: 0, generation: 'old', filters: {} }
      const b = { chat_id: 123, list_key: 'tv_hot', rules_version: 3, generation: 'tv', filters: {} }
      currentMockApi.mocks.patchSubscription.mockRejectedValueOnce(new ApiError('版本冲突', 409)).mockResolvedValueOnce({})
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())
      const store = useHotlistStore()
      const r = await store.applyRulesTo([a, b], { min_rating: 8 })
      expect(currentMockApi.mocks.patchSubscription).toHaveBeenNthCalledWith(1, 123, 'movie_top250', { auto_rules: { min_rating: 8 }, top_n: null }, { expected_version: 0, expected_generation: 'old' })
      expect(currentMockApi.mocks.patchSubscription).toHaveBeenNthCalledWith(2, 123, 'tv_hot', { auto_rules: { min_rating: 8 }, top_n: null }, { expected_version: 3, expected_generation: 'tv' })
      expect(r.applied).toBe(1)
      expect(r.failed[0].sub).toEqual(a)
      expect(r.failed[0].detail).toContain('重新加载')
      expect(r.failed[0].detail).toContain('关闭批量抽屉')
    })

    const subA = {
      chat_id: 123,
      list_key: 'movie_top250',
      filters: { auto_rules: { min_rating: 6, tag_white: ['动画'], region: 'jp' }, top_n: 50 },
    }
    const subB = { chat_id: -100999, list_key: 'tv_hot', filters: {} }

    it('逐个写回：表单管的字段换成新规则，类型标签和旧地区原样保留，top_n 同步', async () => {
      currentMockApi.mocks.patchSubscription.mockResolvedValue({})
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())
      const progress: Array<[number, number]> = []

      const store = useHotlistStore()
      const r = await store.applyRulesTo([subA, subB], { min_rating: 7.5, auto_top_n: 30 }, (done, total) => progress.push([done, total]))

      expect(currentMockApi.mocks.patchSubscription).toHaveBeenNthCalledWith(1, 123, 'movie_top250', {
        auto_rules: { min_rating: 7.5, auto_top_n: 30, tag_white: ['动画'], region: 'jp' },
        top_n: 30,
      })
      expect(currentMockApi.mocks.patchSubscription).toHaveBeenNthCalledWith(2, -100999, 'tv_hot', {
        auto_rules: { min_rating: 7.5, auto_top_n: 30 },
        top_n: 30,
      })
      expect(progress).toEqual([
        [1, 2],
        [2, 2],
      ])
      expect(r).toEqual({ applied: 2, failed: [] })
      expect(currentMockApi.mocks.fetchList).toHaveBeenCalledTimes(1)
    })

    it('新规则不限前 N 名：top_n 发 null 清掉旧值', async () => {
      currentMockApi.mocks.patchSubscription.mockResolvedValue({})
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())

      const store = useHotlistStore()
      await store.applyRulesTo([subA], { min_rating: 7 })

      expect(currentMockApi.mocks.patchSubscription).toHaveBeenCalledWith(123, 'movie_top250', {
        auto_rules: { min_rating: 7, tag_white: ['动画'], region: 'jp' },
        top_n: null,
      })
    })

    it('单个失败不中断其余，失败的带原因列出；全部失败不重新加载', async () => {
      currentMockApi.mocks.patchSubscription.mockRejectedValueOnce(new Error('订阅不存在')).mockResolvedValueOnce({})
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())

      const store = useHotlistStore()
      const r = await store.applyRulesTo([subA, subB], { min_rating: 8 })

      expect(currentMockApi.mocks.patchSubscription).toHaveBeenCalledTimes(2)
      expect(r.applied).toBe(1)
      expect(r.failed).toEqual([{ sub: subA, detail: '订阅不存在' }])

      currentMockApi.mocks.fetchList.mockClear()
      currentMockApi.mocks.patchSubscription.mockRejectedValue(new Error('网络异常'))
      const all = await store.applyRulesTo([subB], { min_rating: 8 })
      expect(all).toEqual({ applied: 0, failed: [{ sub: subB, detail: '网络异常' }] })
      expect(currentMockApi.mocks.fetchList).not.toHaveBeenCalled()
    })
  })

  // ============ dirty / saveDirty ============

  describe('dirty state management', () => {
    it('setDirtyField 更新 current', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7 } }),
      )

      const store = useHotlistStore()
      await store.loadList()

      store.setDirtyField('min_rating', 8.5)
      expect(store.dirty.current.min_rating).toBe(8.5)
    })

    it('setDirtyField undefined/null/空字符串 删除字段', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7, media: 'movie' } }),
      )

      const store = useHotlistStore()
      await store.loadList()

      store.setDirtyField('media', undefined)
      expect(store.dirty.current).not.toHaveProperty('media')
    })

    it('discardDirty 恢复到 original', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7 } }),
      )

      const store = useHotlistStore()
      await store.loadList()

      store.setDirtyField('min_rating', 9)
      store.discardDirty()

      expect(store.dirty.current).toEqual({ min_rating: 7 })
    })

    it('dirtyActive 计算属性', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7 } }),
      )

      const store = useHotlistStore()
      await store.loadList()

      expect(store.dirtyActive).toBe(false)

      store.setDirtyField('min_rating', 9)
      expect(store.dirtyActive).toBe(true)
    })

    it('saveDirty 成功：更新 original 和 defaultRules', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7 } }),
      )
      currentMockApi.mocks.saveDefaultRules.mockResolvedValue({
        ok: true,
        rules: { min_rating: 9 },
      })

      const store = useHotlistStore()
      await store.loadList()

      store.setDirtyField('min_rating', 9)
      const result = await store.saveDirty()

      expect(result.ok).toBe(true)
      expect(store.defaultRules).toEqual({ min_rating: 9 })
      expect(store.dirty.original).toEqual({ min_rating: 9 })
      expect(store.dirty.current).toEqual({ min_rating: 9 })
    })

    it('saveDirty 失败：返回错误信息', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ default_rules: { min_rating: 7 } }),
      )
      currentMockApi.mocks.saveDefaultRules.mockRejectedValue(new Error('保存失败'))

      const store = useHotlistStore()
      await store.loadList()

      store.setDirtyField('min_rating', 9)
      const result = await store.saveDirty()

      expect(result.ok).toBe(false)
      expect(result.detail).toBe('保存失败')
    })
  })

  // ============ helper methods ============

  describe('helper methods', () => {
    it('subscribedKeys 返回已订阅的 key 集合', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({
          subscriptions: [
            { chat_id: 123, list_key: 'movie_top250' },
            { chat_id: 123, list_key: 'tv_hot' },
          ],
        }),
      )

      const store = useHotlistStore()
      await store.loadList()

      const keys = store.subscribedKeys()
      expect(keys.has('movie_top250')).toBe(true)
      expect(keys.has('tv_hot')).toBe(true)
      expect(keys.size).toBe(2)
    })

    it('prefSubscription 只返回默认会话（pref_chat_id）的那条订阅', async () => {
      // 同一榜单可能订阅到多个会话；发现榜单页只管理默认会话那条，
      // 不能按 list_key 取第一条，否则「取消订阅」可能删掉群组里的订阅。
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({
          pref_chat_id: 123,
          subscriptions: [
            { chat_id: -100999, list_key: 'movie_top250', mode: 'digest' },
            { chat_id: 123, list_key: 'movie_top250', mode: 'incremental' },
            { chat_id: -100999, list_key: 'tv_hot', mode: 'incremental' },
          ],
        }),
      )

      const store = useHotlistStore()
      await store.loadList()

      expect(store.prefSubscription('movie_top250')?.chat_id).toBe(123)
      expect(store.prefSubscription('tv_hot')).toBeUndefined()
      expect(store.prefSubscription('nonexist')).toBeUndefined()
    })

    it('snapshotFor 返回对应快照', async () => {
      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())

      const store = useHotlistStore()
      await store.loadList()

      expect(store.snapshotFor('movie_top250')).toBeDefined()
      expect(store.snapshotFor('nonexist')).toBeUndefined()
    })

    it('ignoreCountFor 按后端的 chat::list 键取忽略计数', async () => {
      // 键格式以后端为准：douban_hotlist/store_ignore_ops.py count_ignores_bulk 返回 "<chat_id>::<list_key>"
      currentMockApi.mocks.fetchList.mockResolvedValue(
        makeListPayload({ ignores: { '123::movie_top250': 3 } }),
      )

      const store = useHotlistStore()
      await store.loadList()

      expect(store.ignoreCountFor(123, 'movie_top250')).toBe(3)
      expect(store.ignoreCountFor(123, 'nonexist')).toBe(0)
    })
  })

  // ============ UI state ============

  describe('UI state (drawer / editing / addModal / filters)', () => {
    it('openDrawer / closeDrawer', () => {
      const store = useHotlistStore()

      store.openDrawer('movie_top250', 123)
      expect(store.drawer.open).toBe(true)
      expect(store.drawer.listKey).toBe('movie_top250')
      expect(store.drawer.chatId).toBe(123)

      store.closeDrawer()
      expect(store.drawer.open).toBe(false)
    })

    it('openEditing / closeEditing', () => {
      const store = useHotlistStore()

      store.openEditing('tv_hot', 456)
      expect(store.editing.open).toBe(true)
      expect(store.editing.listKey).toBe('tv_hot')

      store.closeEditing()
      expect(store.editing.open).toBe(false)
    })

    it('openAddModal / closeAddModal', () => {
      const store = useHotlistStore()

      store.openAddModal()
      expect(store.addModal.open).toBe(true)

      store.closeAddModal()
      expect(store.addModal.open).toBe(false)
    })

    it('resetFilters 清空所有筛选', () => {
      const store = useHotlistStore()
      store.filters.search = 'test'
      store.filters.status = 'error'
      store.filters.kind = 'tv'

      store.resetFilters()

      expect(store.filters).toEqual({ search: '', status: '', kind: '' })
    })
  })

  describe('subs 分页', () => {
    it('默认在第一页，pageSize 为正整数', () => {
      const store = useHotlistStore()
      expect(store.subsPage).toBe(1)
      expect(store.subsPageSize).toBeGreaterThan(0)
    })

    it('setSubsPage 越界被夹到 >=1', () => {
      const store = useHotlistStore()
      store.setSubsPage(-3)
      expect(store.subsPage).toBe(1)
    })

    it('setSubsPage 设置合法页码', () => {
      const store = useHotlistStore()
      store.setSubsPage(2)
      expect(store.subsPage).toBe(2)
    })

    it('resetFilters 后回到第一页', () => {
      const store = useHotlistStore()
      store.setSubsPage(3)
      store.resetFilters()
      expect(store.subsPage).toBe(1)
    })

    it('setFilterSearch 改搜索后回到第一页', () => {
      const store = useHotlistStore()
      store.setSubsPage(3)
      store.setFilterSearch('abc')
      expect(store.subsPage).toBe(1)
      expect(store.filters.search).toBe('abc')
    })
  })

  // ============ dispose ============

  describe('dispose', () => {
    it('调用 offRefresh 取消监听', () => {
      const offFn = vi.fn()
      mockOnRefresh.mockReturnValue(offFn)

      const store = useHotlistStore()
      store.dispose()

      expect(offFn).toHaveBeenCalled()
    })
  })

  // ============ onRefresh 集成 ============

  describe('onRefresh integration', () => {
    it('注册 onRefresh 回调', () => {
      useHotlistStore()
      expect(mockOnRefresh).toHaveBeenCalledWith(expect.any(Function))
    })

    it('refresh 触发 loadList', async () => {
      let refreshCb: (() => void) | undefined
      mockOnRefresh.mockImplementation((fn: () => void) => {
        refreshCb = fn
        return vi.fn()
      })

      currentMockApi.mocks.fetchList.mockResolvedValue(makeListPayload())
      useHotlistStore()

      expect(refreshCb).toBeDefined()
      refreshCb!()

      await vi.waitFor(() => {
        expect(currentMockApi.mocks.fetchList).toHaveBeenCalled()
      })
    })
  })
})
