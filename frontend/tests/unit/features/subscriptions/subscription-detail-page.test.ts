import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, ref, toRefs } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { WriteIntent } from '@/api/media/request'
import type { SubscriptionView } from '@/types/media'
import { makeCapabilities } from '../../../fixtures/media/jobs'
import {
  makeCatalogTitle,
  makeCloudAccount,
  makeItem,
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
    ],
  }),
})
const capsLoad = vi.fn().mockResolvedValue(undefined)
const useFakeCaps = defineStore('caps-detail-page-test', () => ({
  ...toRefs(caps),
  load: capsLoad,
  refresh: capsLoad,
  feature: () => ({ available: true, reason: null, actions: ['run'] }),
}))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const cache = reactive<Record<string, SubscriptionView>>({})
const ticks = reactive<Record<string, number>>({})
// 和真 store 一样放在响应式 Map 里：结果未知的写操作留在这里，页面据此显示「用同一个请求再试」
const intents = reactive(new Map<string, WriteIntent>())
const subs = {
  enter: vi.fn(),
  leave: vi.fn(),
  openDetail: vi.fn(async (id: string) => cache[id] ?? null),
  closeDetail: vi.fn(),
  find: (id: string) => cache[id],
  changeTick: (id: string) => ticks[id] ?? 0,
  run: vi.fn(),
  pause: vi.fn(),
  resume: vi.fn(),
  search: vi.fn(),
  intentFor: vi.fn((action: string, id: string) => intents.get(`${action}:${id}`)),
  dismissIntent: vi.fn((action: string, id: string) => void intents.delete(`${action}:${id}`)),
}
const subsState = reactive({ streamState: { status: 'open', degraded: false } })
const useFakeSubs = defineStore('subscriptions-detail-test', () => ({
  ...toRefs(subsState),
  ...subs,
}))
vi.mock('@/features/subscriptions/store', async () => {
  const actual = await vi.importActual<typeof import('@/features/subscriptions/store')>(
    '@/features/subscriptions/store',
  )
  return { ...actual, useSubscriptionsStore: () => useFakeSubs() }
})

const api = { items: vi.fn(), catalogTitle: vi.fn() }
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))

const dirs = { cloudAccounts: vi.fn() }
vi.mock('@/api/media/directories', async () => {
  const actual =
    await vi.importActual<typeof import('@/api/media/directories')>('@/api/media/directories')
  return { ...actual, useMediaDirectoriesApi: () => dirs }
})

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
let editMounts = 0

const { default: DetailPage } = await import('@/features/subscriptions/SubscriptionDetailPage.vue')
const { ApiError } = await import('@/api/errors')
const { WriteOutcomeUnknownError, createIntent } = await import('@/api/media/request')

let wrapper: VueWrapper | null = null
let router: ReturnType<typeof createRouter>
async function mountPage(url = '/admin/subscriptions/sub_1') {
  const Stub = { template: '<div />' }
  router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/admin/subscriptions', component: Stub },
      { path: '/admin/subscriptions/:id', component: Stub },
      { path: '/admin/tasks', component: Stub },
      { path: '/admin/hotlist', component: Stub },
      { path: '/admin/dedup', component: Stub },
      { path: '/admin/dedup/monitor', component: Stub },
    ],
  })
  await router.push(url)
  await router.isReady()
  wrapper = mount(DetailPage, {
    attachTo: document.body,
    global: {
      plugins: [router],
      stubs: {
        teleport: true,
        JobDrawer: {
          props: ['jobId', 'now'],
          template: '<div data-test="job-drawer">{{ jobId }}</div>',
        },
        RunHistory: {
          props: ['subscriptionId', 'reloadKey', 'now'],
          emits: ['open'],
          template:
            '<div data-test="runs">{{ subscriptionId }}:{{ reloadKey }}<button data-test="fake-open" @click="$emit(\'open\', \'job_9\')" /></div>',
        },
        ManualSources: {
          props: ['sub', 'reloadKey', 'readOnly', 'now'],
          emits: ['openJob'],
          template:
            '<div data-test="sources">{{ sub.subscription_id }}:{{ reloadKey }}:{{ readOnly }}<button data-test="fake-source-job" @click="$emit(\'openJob\', \'job_v\')" /></div>',
        },
        RefetchDialog: {
          props: ['open', 'sub', 'seasons'],
          emits: ['close', 'done', 'openJob'],
          template:
            '<div v-if="open" data-test="refetch">{{ seasons.join(",") }}<button data-test="refetch-done" @click="$emit(\'done\', { job_id: \'job_r\', state: \'queued\', attempt_no: 1, revision: 1, created: true })" /></div>',
        },
        ArchiveDialog: {
          props: ['open', 'sub', 'accountLabel'],
          emits: ['close', 'archived', 'cleaned', 'openJob'],
          template:
            "<div v-if=\"open\" data-test=\"archive\" :data-account=\"accountLabel('binding_115')\">{{ sub.lifecycle }}<button data-test=\"archive-done\" @click=\"$emit('archived', { ...sub, lifecycle: 'archived' }); $emit('close')\" /><button data-test=\"cleanup-done\" @click=\"$emit('cleaned', { job_id: 'job_c', state: 'queued', attempt_no: 1, revision: 1, created: true }); $emit('close')\" /><button data-test=\"archive-job\" @click=\"$emit('openJob', 'job_7')\" /></div>",
        },
        EditSubscription: {
          props: ['sub', 'readOnly'],
          emits: ['dirty'],
          mounted() {
            editMounts += 1
          },
          template:
            '<div data-test="edit">{{ sub.subscription_id }}:{{ readOnly }}<button data-test="make-dirty" @click="$emit(\'dirty\', true)" /><button data-test="make-clean" @click="$emit(\'dirty\', false)" /></div>',
        },
        SearchPreview: {
          props: ['sub', 'jobId', 'reloadKey', 'readOnly', 'starting', 'now'],
          emits: ['start', 'openJob'],
          template:
            '<div data-test="search">{{ jobId }}:{{ starting }}<button data-test="fake-start" @click="$emit(\'start\')" /><button data-test="fake-search-job" @click="$emit(\'openJob\', jobId)" /></div>',
        },
      },
    },
  })
  await flushPromises()
  return wrapper
}

describe('订阅详情页', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    editMounts = 0
    confirm.mockResolvedValue(true)
    for (const key of Object.keys(cache)) delete cache[key]
    for (const key of Object.keys(ticks)) delete ticks[key]
    intents.clear()
    cache.sub_1 = makeSubscription()
    Object.assign(caps, { status: 'available', available: true, subscriptionBackend: 'native' })
    api.items
      .mockResolvedValueOnce({ items: [makeItem({ episode: 1 })], next_cursor: 'c2', total: null })
      .mockResolvedValue({ items: [makeItem({ episode: 2 })], next_cursor: null, total: null })
    api.catalogTitle.mockResolvedValue(makeCatalogTitle())
    dirs.cloudAccounts.mockResolvedValue([makeCloudAccount({ name: '主账号' })])
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('读订阅和全部季集记录（翻完所有页），画季集矩阵；剧集再读 TMDB 季列表补全集数', async () => {
    const w = await mountPage()
    expect(subs.enter).toHaveBeenCalledTimes(1)
    expect(subs.openDetail).toHaveBeenCalledWith('sub_1')
    expect(w.find('h1').text()).toBe('绝命毒师')
    expect(api.items.mock.calls.map(([id, q]) => [id, q])).toEqual([
      ['sub_1', { limit: 200, cursor: null }],
      ['sub_1', { limit: 200, cursor: 'c2' }],
    ])
    expect(api.catalogTitle).toHaveBeenCalledWith('tv', 1396, expect.any(AbortSignal))
    // 第 1 季 TMDB 有 7 集
    expect(w.findAll('[data-cell^="1-"]')).toHaveLength(7)
    // 账号写名字，同目录选择器
    expect(w.find('[data-fact="target"]').text()).toContain('115 · 主账号')
    expect(w.find('[data-fact="target"]').text()).not.toContain('pan115')
  })

  it('账号名没读到时写网盘和绑定尾号，不写成「115 · pan115 · …」', async () => {
    dirs.cloudAccounts.mockReset()
    dirs.cloudAccounts.mockRejectedValue(new Error('断网'))
    const w = await mountPage()
    const target = w.find('[data-fact="target"]').text()
    expect(target).toContain('115 · 9f3c2a')
    expect(target).not.toContain('pan115')
  })

  it('订阅不存在时写明并给回列表的链接；读失败给重试', async () => {
    delete cache.sub_1
    const w = await mountPage()
    expect(w.find('[data-test="missing"]').text()).toContain('订阅不存在')
    w.unmount()
    wrapper = null
    cache.sub_1 = makeSubscription()
    subs.openDetail.mockRejectedValueOnce(new Error('断网'))
    const v = await mountPage()
    expect(v.text()).toContain('订阅没读到')
    await v.find('.error-card button').trigger('click')
    await flushPromises()
    expect(v.find('h1').text()).toBe('绝命毒师')
  })

  it('立即运行按回执提示；已有一轮在跑时写「已关联」；点「查看任务」打开任务详情', async () => {
    subs.run.mockResolvedValue({
      job_id: 'job_9',
      state: 'running',
      attempt_no: 1,
      revision: 3,
      created: false,
    })
    const w = await mountPage()
    await w.find('[data-action="run"]').trigger('click')
    await flushPromises()
    expect(subs.run).toHaveBeenCalledWith(cache.sub_1)
    const [message, opts] = toast.info.mock.calls[0] ?? toast.success.mock.calls[0]
    expect(message).toBe('立即运行：已有任务在跑，已关联到它')
    opts.action.onClick()
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBe('job_9')
    expect(w.find('[data-test="job-drawer"]').text()).toBe('job_9')
  })

  it('启用中的给「暂停」，暂停的给「恢复」；恢复后写明不会马上跑', async () => {
    subs.pause.mockImplementation(async () => {
      cache.sub_1 = { ...cache.sub_1, lifecycle: 'paused', revision: 4 }
      return cache.sub_1
    })
    subs.resume.mockImplementation(async () => cache.sub_1)
    const w = await mountPage()
    expect(w.find('[data-action="resume"]').exists()).toBe(false)
    await w.find('[data-action="pause"]').trigger('click')
    await flushPromises()
    expect(subs.pause).toHaveBeenCalled()
    await w.find('[data-action="resume"]').trigger('click')
    await flushPromises()
    expect(toast.success).toHaveBeenLastCalledWith('已恢复：下次按定时运行，不会马上跑')
  })

  it('版本冲突提示已刷新、再点一次；结果未知显示「用同一个请求再试」，重发、我已核对都接到 store', async () => {
    subs.pause.mockRejectedValueOnce(new ApiError('已被其他操作修改', 409, 'REVISION_CONFLICT'))
    const w = await mountPage()
    await w.find('[data-action="pause"]').trigger('click')
    await flushPromises()
    expect(toast.warn).toHaveBeenCalledWith('暂停：订阅刚被别处改过，已经刷新，请再点一次')

    const intent = createIntent({ method: 'POST', path: '/x', description: '暂停订阅：绝命毒师' })
    const lost = async () => {
      intent.state = 'unknown'
      intents.set('pause:sub_1', intent)
      throw new WriteOutcomeUnknownError(intent, new Error('断网'))
    }
    subs.pause.mockImplementationOnce(lost)
    await w.find('[data-action="pause"]').trigger('click')
    await flushPromises()
    expect(toast.warn).toHaveBeenLastCalledWith('暂停：没收到结果，请核对后再试')
    expect(w.find('.m-unknown-outcome').text()).toContain('暂停订阅：绝命毒师')
    // 重发还是没收到结果：提示留着
    subs.pause.mockImplementationOnce(lost)
    await w.find('[data-action="resend"]').trigger('click')
    await flushPromises()
    expect(subs.pause).toHaveBeenCalledTimes(3)
    expect(w.find('.m-unknown-outcome').exists()).toBe(true)
    await w.find('[data-action="dismiss"]').trigger('click')
    await flushPromises()
    expect(subs.dismissIntent).toHaveBeenCalledWith('pause', 'sub_1')
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('运行记录标签：地址带 ?tab=runs；点一轮打开任务详情；订阅类任务结束就重读季集和运行记录', async () => {
    const w = await mountPage()
    await w.find('[data-tab="runs"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.tab).toBe('runs')
    expect(w.find('[data-test="runs"]').text()).toContain('sub_1:0')
    await w.find('[data-test="fake-open"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBe('job_9')
    api.items.mockClear()
    ticks.sub_1 = 1
    await flushPromises()
    expect(api.items).toHaveBeenCalled()
    expect(w.find('[data-test="runs"]').text()).toContain('sub_1:1')
  })

  it('自选来源标签：地址带 ?tab=sources；把订阅、只读和 reloadKey 交给它；它要看任务就打开任务详情', async () => {
    const w = await mountPage()
    await w.find('[data-tab="sources"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.tab).toBe('sources')
    expect(w.find('[data-test="sources"]').text()).toBe('sub_1:0:false')
    await w.find('[data-test="fake-source-job"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBe('job_v')
  })

  it('搜索预览：顶部动作和标签里的「开始」都发起搜索，转到搜索预览标签并把任务 ID 放进地址', async () => {
    subs.search.mockResolvedValue({
      job_id: 'job_s',
      state: 'queued',
      attempt_no: 1,
      revision: 1,
      created: true,
    })
    const w = await mountPage()
    await w.find('[data-action="search"]').trigger('click')
    await flushPromises()
    expect(subs.search).toHaveBeenCalledWith(cache.sub_1)
    expect(router.currentRoute.value.query).toMatchObject({ tab: 'search', search: 'job_s' })
    expect(w.find('[data-test="search"]').text()).toBe('job_s:false')
    let resolveSearch: (value: unknown) => void = () => {}
    subs.search.mockImplementationOnce(() => new Promise((resolve) => (resolveSearch = resolve)))
    await w.find('[data-test="fake-start"]').trigger('click')
    await flushPromises()
    // 发起中：标签里的按钮要知道
    expect(w.find('[data-test="search"]').text()).toBe('job_s:true')
    resolveSearch({ job_id: 'job_t', state: 'queued', attempt_no: 1, revision: 1, created: true })
    await flushPromises()
    expect(router.currentRoute.value.query.search).toBe('job_t')
    expect(w.find('[data-test="search"]').text()).toBe('job_t:false')
    await w.find('[data-test="fake-search-job"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBe('job_t')

    subs.search.mockRejectedValueOnce(new ApiError('已被其他操作修改', 409, 'REVISION_CONFLICT'))
    await w.find('[data-test="fake-start"]').trigger('click')
    await flushPromises()
    expect(toast.warn).toHaveBeenLastCalledWith('搜索预览：订阅刚被别处改过，已经刷新，请再点一次')
    expect(router.currentRoute.value.query.search).toBe('job_t')
  })

  it('编辑标签：地址带 ?tab=edit；切到别的标签再回来编辑不重来；归档的没有编辑', async () => {
    const w = await mountPage()
    await w.find('[data-tab="edit"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.tab).toBe('edit')
    expect(w.find('[data-test="edit"]').text()).toBe('sub_1:false')
    await w.find('[data-tab="runs"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="edit"]').isVisible()).toBe(false)
    await w.find('[data-tab="edit"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="edit"]').isVisible()).toBe(true)
    expect(editMounts).toBe(1)
    w.unmount()
    wrapper = null
    cache.sub_1 = makeSubscription({ lifecycle: 'archived' })
    const v = await mountPage('/admin/subscriptions/sub_1?tab=edit')
    expect(v.find('[data-tab="edit"]').exists()).toBe(false)
    expect(v.find('[data-test="edit"]').exists()).toBe(false)
    expect(v.find('[data-tab="items"]').classes()).toContain('is-active')
  })

  it('编辑里有没保存的修改：离开页面、换订阅都先确认，选留下就不走', async () => {
    cache.sub_2 = makeSubscription({ subscription_id: 'sub_2' })
    const w = await mountPage('/admin/subscriptions/sub_1?tab=edit')
    await w.find('[data-test="make-dirty"]').trigger('click')
    confirm.mockResolvedValueOnce(false)
    await router.push('/admin/tasks')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ danger: true }))
    expect(router.currentRoute.value.path).toBe('/admin/subscriptions/sub_1')
    confirm.mockResolvedValueOnce(false)
    await router.push('/admin/subscriptions/sub_2')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/admin/subscriptions/sub_1')
    // 只切标签不问
    await router.push('/admin/subscriptions/sub_1?tab=runs')
    await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(2)
    await w.find('[data-test="make-clean"]').trigger('click')
    await router.push('/admin/tasks')
    await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(router.currentRoute.value.path).toBe('/admin/tasks')

    // 页面卸载后不再拦
    await router.push('/admin/subscriptions/sub_1?tab=edit')
    await flushPromises()
    await w.find('[data-test="make-dirty"]').trigger('click')
    w.unmount()
    wrapper = null
    await router.push('/admin/tasks')
    await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(router.currentRoute.value.path).toBe('/admin/tasks')
  })

  it('重找：选了哪几季就给哪几季；全部季时用季集记录和 TMDB 里有的；完成后按回执提示、能打开任务', async () => {
    cache.sub_1 = makeSubscription({
      selection: { mode: 'explicit', seasons: [2], include_specials: false },
    })
    const w = await mountPage()
    await w.find('[data-action="refetch"]').trigger('click')
    expect(w.find('[data-test="refetch"]').text()).toBe('2')
    await w.find('[data-test="refetch-done"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="refetch"]').exists()).toBe(false)
    const [message, opts] = toast.success.mock.calls.at(-1) ?? []
    expect(message).toBe('重找：已受理，进了队列')
    opts.action.onClick()
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBe('job_r')
    w.unmount()
    wrapper = null

    cache.sub_1 = makeSubscription({
      selection: { mode: 'all', seasons: [], include_specials: false },
    })
    const v = await mountPage()
    await v.find('[data-action="refetch"]').trigger('click')
    // TMDB 里有特别篇也不算（订阅没选特别篇）
    expect(v.find('[data-test="refetch"]').text()).toBe('1,2')
  })

  it('归档：顶部「归档」打开对话框；归档完提示；已归档的从提示条里「清理文件…」打开；清理按回执提示', async () => {
    const w = await mountPage()
    await w.find('[data-action="archive"]').trigger('click')
    expect(w.find('[data-test="archive"]').text()).toBe('active')
    // 清理分组的账号名和「存到」同一个来源
    expect(w.find('[data-test="archive"]').attributes('data-account')).toBe('115 · 主账号')
    await w.find('[data-test="archive-done"]').trigger('click')
    await flushPromises()
    expect(toast.success).toHaveBeenLastCalledWith('已归档：不再运行，以后新建同一部作品会恢复它')
    expect(w.find('[data-test="archive"]').exists()).toBe(false)
    w.unmount()
    wrapper = null

    cache.sub_1 = makeSubscription({ lifecycle: 'archived' })
    const v = await mountPage()
    await v.find('[data-action="cleanup"]').trigger('click')
    expect(v.find('[data-test="archive"]').text()).toBe('archived')
    await v.find('[data-test="archive-job"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBe('job_7')
    expect(v.find('[data-test="archive"]').exists()).toBe(false)
    await v.find('[data-action="cleanup"]').trigger('click')
    await v.find('[data-test="cleanup-done"]').trigger('click')
    await flushPromises()
    const [message, opts] = toast.success.mock.calls.at(-1) ?? []
    expect(message).toBe('清理：已受理，进了队列')
    expect(opts.action.label).toBe('查看任务')
  })

  it('只读时归档和清理都点不了', async () => {
    caps.subscriptionBackend = 'mediahelp'
    const w = await mountPage()
    expect(w.find('[data-action="archive"]').attributes('disabled')).toBeDefined()
    expect(w.find('[data-action="refetch"]').attributes('disabled')).toBeDefined()
    w.unmount()
    wrapper = null
    cache.sub_1 = makeSubscription({ lifecycle: 'archived' })
    const v = await mountPage()
    expect(v.find('[data-action="cleanup"]').attributes('disabled')).toBeDefined()
  })

  it('同一页换到另一个订阅：退订旧的、读新的季集', async () => {
    cache.sub_2 = makeSubscription({ subscription_id: 'sub_2', display_name: '风骚律师' })
    const w = await mountPage()
    api.items.mockClear()
    api.items.mockResolvedValue({ items: [], next_cursor: null, total: null })
    await router.push('/admin/subscriptions/sub_2')
    await flushPromises()
    expect(subs.closeDetail).toHaveBeenCalledWith('sub_1')
    expect(subs.openDetail).toHaveBeenLastCalledWith('sub_2')
    expect(api.items.mock.calls[0]?.[0]).toBe('sub_2')
    expect(w.find('h1').text()).toBe('风骚律师')
    expect(subs.enter).toHaveBeenCalledTimes(1)
  })

  it('电影写保存情况；归档的写明并收起动作；只读时动作都点不了；离开时退订', async () => {
    cache.sub_1 = makeMovieSubscription({ subscription_id: 'sub_1', lifecycle: 'archived' })
    api.items.mockReset()
    api.items.mockResolvedValue({
      items: [makeItem({ season: 0, episode: 0 })],
      next_cursor: null,
      total: null,
    })
    const w = await mountPage()
    expect(api.catalogTitle).not.toHaveBeenCalled()
    expect(w.find('[data-test="movie-state"]').text()).toContain('已有 STRM')
    expect(w.find('[data-test="archived"]').exists()).toBe(true)
    expect(w.find('[data-action="run"]').exists()).toBe(false)
    // 卸载时路由已经先重置（切页面时也是 route 先变、页面后卸载），退订不能靠那时的 route.params
    w.unmount()
    wrapper = null
    expect(subs.leave).toHaveBeenCalledTimes(1)
    expect(subs.closeDetail).toHaveBeenCalledWith('sub_1')

    cache.sub_1 = makeSubscription()
    caps.subscriptionBackend = 'mediahelp'
    const v = await mountPage()
    expect(v.find('[data-test="read-only"]').exists()).toBe(true)
    expect(v.find('[data-action="run"]').attributes('disabled')).toBeDefined()
  })
})
