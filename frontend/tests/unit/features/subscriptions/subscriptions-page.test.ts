import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, ref, toRefs } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { SubscriptionView } from '@/types/media'
import { makeCapabilities } from '../../../fixtures/media/jobs'
import { makeMovieSubscription, makeSubscription } from '../../../fixtures/media/subscriptions'

vi.mock('@/features/media/useMediaActivity', () => ({
  useMediaActivity: () => ({ rapid: ref(false), refresh: vi.fn().mockResolvedValue(undefined) }),
}))

const caps = reactive({
  status: 'available',
  available: true,
  reason: null as string | null,
  subscriptionBackend: 'native' as 'native' | 'mediahelp' | null,
  data: makeCapabilities({
    target_bindings: [
      {
        binding_id: 'binding_115',
        provider_id: 'pan115',
        account_hint: '主号',
        state: 'verified',
        credential_revision: 1,
      },
      {
        binding_id: 'binding_q',
        provider_id: 'quark',
        account_hint: null,
        state: 'verified',
        credential_revision: 1,
      },
    ],
  }),
})
const subscriptionsFeature = reactive({ available: true, reason: null as string | null })
const capsLoad = vi.fn().mockResolvedValue(undefined)
const useFakeCaps = defineStore('caps-subscriptions-page-test', () => ({
  ...toRefs(caps),
  load: capsLoad,
  refresh: capsLoad,
  feature: (name: string) =>
    name === 'subscriptions'
      ? { ...subscriptionsFeature, actions: ['run'] }
      : { available: true, reason: null, actions: [] },
}))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const EMPTY = { title: '', lifecycle: '', media_type: '', binding_id: '', progress: '' }
const subsState = reactive({
  filters: { ...EMPTY },
  list: [] as SubscriptionView[],
  hasMore: false,
  listLoading: false,
  listLoaded: true,
  listError: null as unknown,
  streamState: { status: 'open', degraded: false },
})
const subs = {
  enter: vi.fn(),
  leave: vi.fn(),
  startList: vi.fn().mockResolvedValue(undefined),
  loadMore: vi.fn().mockResolvedValue(undefined),
  setFilters: vi.fn(async (patch: Partial<typeof EMPTY>) => {
    Object.assign(subsState.filters, patch)
    return null
  }),
  batch: vi.fn(),
  runAll: vi.fn(),
  find: vi.fn(),
  prefetch: vi.fn(),
  intentFor: vi.fn(),
  dismissIntent: vi.fn(),
}
const useFakeSubs = defineStore('subscriptions-page-test', () => ({
  ...toRefs(subsState),
  ...subs,
}))
vi.mock('@/features/subscriptions/store', async () => {
  const actual = await vi.importActual<typeof import('@/features/subscriptions/store')>(
    '@/features/subscriptions/store',
  )
  return { ...actual, useSubscriptionsStore: () => useFakeSubs() }
})

const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: SubscriptionsPage } =
  await import('@/features/subscriptions/SubscriptionsPage.vue')

let wrapper: VueWrapper | null = null
let router: ReturnType<typeof createRouter>
async function mountPage(url = '/admin/subscriptions') {
  const Stub = { template: '<div />' }
  router = createRouter({
    history: createMemoryHistory(),
    routes: [
      '/admin/subscriptions',
      '/admin/subscriptions/:id',
      '/admin/tasks',
      '/admin/hotlist',
      '/admin/dedup',
      '/admin/dedup/monitor',
    ].map((path) => ({ path, component: Stub })),
  })
  await router.push(url)
  await router.isReady()
  wrapper = mount(SubscriptionsPage, {
    attachTo: document.body,
    global: { plugins: [router], stubs: { teleport: true } },
  })
  await flushPromises()
  return wrapper
}

describe('订阅列表页', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    Object.assign(caps, {
      status: 'available',
      available: true,
      reason: null,
      subscriptionBackend: 'native',
    })
    Object.assign(subscriptionsFeature, { available: true, reason: null })
    Object.assign(subsState, {
      filters: { ...EMPTY },
      list: [],
      hasMore: false,
      listLoading: false,
      listLoaded: true,
      listError: null,
    })
    subsState.streamState.degraded = false
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    vi.useRealTimers()
  })

  it('原生后端不可用时整页说明原因，不读列表', async () => {
    Object.assign(caps, { status: 'unavailable', available: false, reason: 'NOT_DEPLOYED' })
    const w = await mountPage()
    expect(w.text()).toContain('订阅暂时不可用')
    expect(w.text()).toContain('升级后才能用订阅')
    expect(subs.startList).not.toHaveBeenCalled()
  })

  it('订阅功能本身不可用时写出原因，不读列表', async () => {
    Object.assign(subscriptionsFeature, { available: false, reason: 'MEDIA_SCHEMA_REQUIRED' })
    const w = await mountPage()
    expect(w.find('[data-test="feature-unavailable"]').exists()).toBe(true)
    expect(subs.startList).not.toHaveBeenCalled()
  })

  it('能用时进页面就订阅事件、读第一页；每个订阅一张卡；离开时退订', async () => {
    subsState.list = [makeSubscription(), makeMovieSubscription()]
    subsState.hasMore = true
    const w = await mountPage()
    expect(subs.enter).toHaveBeenCalledTimes(1)
    expect(subs.startList).toHaveBeenCalledTimes(1)
    expect(w.findAll('.sc')).toHaveLength(2)
    expect(w.find('.sc').attributes('href')).toBe('/admin/subscriptions/sub_1')
    expect(w.find('[data-test="load-more"]').exists()).toBe(true)
    await w.find('[data-test="load-more"]').trigger('click')
    expect(subs.loadMore).toHaveBeenCalled()
    w.unmount()
    wrapper = null
    expect(subs.leave).toHaveBeenCalledTimes(1)
  })

  it('筛选：状态、类型、账号、完成度改了就从头读；名称停手 300 毫秒再读', async () => {
    subsState.list = [makeSubscription()]
    const w = await mountPage()
    await w.find('[data-lifecycle="paused"]').trigger('click')
    expect(subs.setFilters).toHaveBeenLastCalledWith({ lifecycle: 'paused' })
    expect(w.find('[data-lifecycle="paused"]').classes()).toContain('is-active')
    await w.find('[data-media-type="tv"]').trigger('click')
    expect(subs.setFilters).toHaveBeenLastCalledWith({ media_type: 'tv' })
    const account = w.find<HTMLSelectElement>('select[data-filter="binding"]')
    expect(account.findAll('option').map((o) => o.text())).toEqual([
      '全部账号',
      '115 · 主号',
      '夸克 · binding_q',
    ])
    await account.setValue('binding_q')
    expect(subs.setFilters).toHaveBeenLastCalledWith({ binding_id: 'binding_q' })
    await w.find<HTMLSelectElement>('select[data-filter="progress"]').setValue('incomplete')
    expect(subs.setFilters).toHaveBeenLastCalledWith({ progress: 'incomplete' })

    vi.useFakeTimers()
    subs.setFilters.mockClear()
    await w.find<HTMLInputElement>('input[data-filter="title"]').setValue('毒')
    vi.advanceTimersByTime(299)
    expect(subs.setFilters).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(subs.setFilters).toHaveBeenCalledWith({ title: '毒' })
  })

  it('一个订阅都没有时引导新建；有筛选时给「清除筛选」', async () => {
    const w = await mountPage()
    expect(w.find('[data-test="empty"]').text()).toContain('还没有订阅')
    await w.find('[data-test="empty-new"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.new).toBe('1')
    subsState.filters.lifecycle = 'paused'
    await flushPromises()
    expect(w.find('[data-test="empty"]').text()).toContain('没有符合筛选的订阅')
    await w.find('[data-test="clear-filters"]').trigger('click')
    expect(subs.setFilters).toHaveBeenLastCalledWith(EMPTY)
  })

  it('列表读失败给错误和重试；实时更新连不上时写明', async () => {
    subsState.listError = new Error('断网')
    subsState.listLoaded = false
    subsState.streamState.degraded = true
    const w = await mountPage()
    expect(w.find('[data-test="stream-degraded"]').exists()).toBe(true)
    expect(w.text()).toContain('订阅列表没读到')
    await w.find('.error-card button').trigger('click')
    expect(subs.startList).toHaveBeenCalledTimes(2)
  })

  it('订阅仍由 MediaHelp 管理时只读：写明原因，新建、运行全部、批量都点不了', async () => {
    caps.subscriptionBackend = 'mediahelp'
    subsState.list = [makeSubscription()]
    const w = await mountPage()
    expect(w.find('[data-test="read-only"]').text()).toContain('订阅仍由 MediaHelp 管理')
    for (const test of ['new', 'run-all', 'batch-toggle']) {
      expect(w.find(`[data-test="${test}"]`).attributes('disabled')).toBeDefined()
    }
  })
})
