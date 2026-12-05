import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, ref, toRefs } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { SubscriptionView } from '@/types/media'
import { makeCapabilities } from '../../../fixtures/media/jobs'
import {
  makeCloudAccount,
  makeMovieSubscription,
  makeSubscription,
} from '../../../fixtures/media/subscriptions'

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
        // 后端的 account_hint 是「provider_id · 绑定 ID 后 6 位」，账号名在 cloud-accounts 里
        account_hint: 'pan115 · 9f3c2a',
        state: 'verified',
        credential_revision: 1,
      },
      {
        binding_id: 'binding_q',
        provider_id: 'quark',
        account_hint: 'quark · 7d1e0b',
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

const dirs = { cloudAccounts: vi.fn() }
vi.mock('@/api/media/directories', async () => {
  const actual =
    await vi.importActual<typeof import('@/api/media/directories')>('@/api/media/directories')
  return { ...actual, useMediaDirectoriesApi: () => dirs }
})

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
    global: {
      plugins: [router],
      stubs: {
        teleport: true,
        BatchRunDrawer: {
          props: ['batchId'],
          template: '<div data-test="batch-drawer">{{ batchId }}</div>',
        },
        NewSubscriptionDrawer: {
          props: ['open'],
          emits: ['created', 'close'],
          template: `<div v-if="open" data-test="new-drawer">
            <button data-test="fake-created" @click="$emit('created', {
              subscription: { subscription_id: 'sub_new', title: '绝命毒师', display_name: null },
              initial_job: { job_id: 'job_new', state: 'queued', attempt_no: 1, revision: 1, created: true },
            })" />
            <button data-test="fake-close" @click="$emit('close')" />
          </div>`,
        },
      },
    },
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
    // 夸克那个账号已经删了：cloud-accounts 里没有，绑定还在
    dirs.cloudAccounts.mockResolvedValue([makeCloudAccount({ name: '主账号' })])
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
      '115 · 主账号',
      '夸克 · 7d1e0b',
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

  it('批量：勾选后暂停，逐项结果写成功几个、失败的名称和原因；失败的留着勾选', async () => {
    const a = makeSubscription({ subscription_id: 'sub_a' })
    const c = makeMovieSubscription({ subscription_id: 'sub_c' })
    subsState.list = [a, c]
    subs.find.mockImplementation((id: string) =>
      subsState.list.find((s) => s.subscription_id === id),
    )
    subs.batch.mockResolvedValue([
      { subscription_id: 'sub_a', status: 'updated', revision: 4 },
      { subscription_id: 'sub_c', status: 'failed', reason: 'JOB_ALREADY_ACTIVE' },
    ])
    const w = await mountPage()
    await w.find('[data-test="batch-toggle"]').trigger('click')
    const cards = w.findAll('.sc')
    expect(cards[0].element.tagName).toBe('BUTTON')
    await cards[0].trigger('click')
    await cards[1].trigger('click')
    expect(w.find('[data-test="batch-count"]').text()).toContain('已选 2 个')
    await w.find('[data-batch="pause"]').trigger('click')
    await flushPromises()
    expect(subs.batch).toHaveBeenCalledWith('pause', [a, c])
    const result = w.find('[data-test="batch-result"]')
    expect(result.text()).toContain('已暂停 1 个')
    expect(result.text()).toContain('沙丘：已经有任务在跑')
    expect(w.find('[data-test="batch-count"]').text()).toContain('已选 1 个')
    expect(w.findAll('.sc')[1].attributes('aria-pressed')).toBe('true')
  })

  it('批量归档先确认，取消就不发；一次最多选 200 个', async () => {
    subsState.list = Array.from({ length: 201 }, (_, i) =>
      makeSubscription({ subscription_id: `s${String(i).padStart(3, '0')}` }),
    )
    confirm.mockResolvedValue(false)
    const w = await mountPage()
    await w.find('[data-test="batch-toggle"]').trigger('click')
    await w.find('[data-test="select-all"]').trigger('click')
    expect(w.find('[data-test="batch-count"]').text()).toContain('已选 200 个')
    await w.findAll('.sc')[200].trigger('click')
    expect(toast.warn).toHaveBeenCalledWith('一次最多选 200 个')
    await w.find('[data-batch="archive"]').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ danger: true }))
    expect(subs.batch).not.toHaveBeenCalled()
  })

  it('运行全部：先确认，受理后打开结果抽屉（地址带 ?batch=）', async () => {
    subsState.list = [makeSubscription()]
    confirm.mockResolvedValue(true)
    subs.runAll.mockResolvedValue({
      job_id: 'job_batch',
      state: 'queued',
      attempt_no: 1,
      revision: 1,
      created: true,
    })
    const w = await mountPage()
    confirm.mockResolvedValueOnce(false)
    await w.find('[data-test="run-all"]').trigger('click')
    await flushPromises()
    expect(subs.runAll).not.toHaveBeenCalled()
    await w.find('[data-test="run-all"]').trigger('click')
    await flushPromises()
    expect(subs.runAll).toHaveBeenCalledTimes(1)
    expect(router.currentRoute.value.query.batch).toBe('job_batch')
    expect(w.find('[data-test="batch-drawer"]').text()).toBe('job_batch')
    expect(toast.success).toHaveBeenCalled()
  })

  it('从命令面板来（地址带 ?runAll=1）：去掉这个参数并先确认，确认了才运行；只读时不问', async () => {
    subsState.list = [makeSubscription()]
    subs.runAll.mockResolvedValue({
      job_id: 'job_batch',
      state: 'queued',
      attempt_no: 1,
      revision: 1,
      created: true,
    })
    confirm.mockResolvedValueOnce(true)
    const w = await mountPage('/admin/subscriptions?runAll=1')
    await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(router.currentRoute.value.query.runAll).toBeUndefined()
    expect(subs.runAll).toHaveBeenCalledTimes(1)
    expect(router.currentRoute.value.query.batch).toBe('job_batch')
    w.unmount()

    caps.subscriptionBackend = 'mediahelp'
    confirm.mockClear()
    const v = await mountPage('/admin/subscriptions?runAll=1')
    await flushPromises()
    expect(confirm).not.toHaveBeenCalled()
    expect(router.currentRoute.value.query.runAll).toBeUndefined()
    v.unmount()
  })

  it('新建：点按钮打开抽屉（地址带 ?new=1）；建好后关掉抽屉、跳到详情并提示第一轮进了队列', async () => {
    subsState.list = [makeSubscription()]
    const w = await mountPage()
    expect(w.find('[data-test="new-drawer"]').exists()).toBe(false)
    await w.find('[data-test="new"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.new).toBe('1')
    await w.find('[data-test="fake-close"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.new).toBeUndefined()
    await router.replace({ query: { new: '1' } })
    await flushPromises()
    await w.find('[data-test="fake-created"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/admin/subscriptions/sub_new')
    expect(router.currentRoute.value.query.new).toBeUndefined()
    expect(toast.success).toHaveBeenCalledWith('已创建订阅：绝命毒师，第一轮已进了队列')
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
