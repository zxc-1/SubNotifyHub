import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, toRefs } from 'vue'
import { makeCapabilities } from '../../../fixtures/media/jobs'
import {
  makeCatalogTitle,
  makeCloudAccount,
  makeDefaults,
  makeRecommendation,
  makeStrmProfile,
  makeSubscription,
} from '../../../fixtures/media/subscriptions'

const caps = reactive({
  data: makeCapabilities({
    search_sources: {
      tg_public: { available: true, reason: null, actions: ['search'] },
      manual: { available: true, reason: null, actions: [] },
    },
  }),
})
const useFakeCaps = defineStore('caps-new-drawer-test', () => ({ ...toRefs(caps) }))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const api = {
  catalogSearch: vi.fn(),
  catalogTitle: vi.fn(),
  discover: vi.fn(),
  defaults: vi.fn(),
  strmProfiles: vi.fn(),
  videoExtensions: vi.fn(),
}
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))
const dirs = { cloudAccounts: vi.fn() }
vi.mock('@/api/media/directories', async () => {
  const actual =
    await vi.importActual<typeof import('@/api/media/directories')>('@/api/media/directories')
  return { ...actual, useMediaDirectoriesApi: () => dirs }
})
const store = { create: vi.fn() }
vi.mock('@/features/subscriptions/store', () => ({ useSubscriptionsStore: () => store }))

const { default: NewSubscriptionDrawer } =
  await import('@/features/subscriptions/components/NewSubscriptionDrawer.vue')
const { ApiError } = await import('@/api/errors')
const { WriteOutcomeUnknownError, createIntent } = await import('@/api/media/request')

let wrapper: VueWrapper | null = null
async function open() {
  wrapper = mount(NewSubscriptionDrawer, {
    props: { open: true },
    attachTo: document.body,
    global: {
      stubs: { teleport: true, RouterLink: RouterLinkStub, CloudDirPicker: true },
    },
  })
  await flushPromises()
  return wrapper
}

async function search(w: VueWrapper, query: string) {
  await w.find('input[data-field="query"]').setValue(query)
  await w.find('[data-test="search-form"]').trigger('submit')
  await flushPromises()
}

const current = (w: VueWrapper) => w.find('[data-step].is-current').attributes('data-step')

describe('新建订阅抽屉', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    api.defaults.mockResolvedValue(makeDefaults())
    api.strmProfiles.mockResolvedValue({ items: [makeStrmProfile()], next_cursor: null })
    api.videoExtensions.mockResolvedValue(['.mkv', '.mp4'])
    dirs.cloudAccounts.mockResolvedValue([makeCloudAccount()])
    api.catalogSearch.mockResolvedValue({
      items: [makeCatalogTitle()],
      next_cursor: null,
      total: null,
    })
    api.catalogTitle.mockResolvedValue(makeCatalogTitle())
    store.create.mockResolvedValue({
      subscription: makeSubscription({ subscription_id: 'sub_new' }),
      initial_job: {
        job_id: 'job_new',
        state: 'queued',
        attempt_no: 1,
        revision: 1,
        created: true,
      },
    })
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('剧集：搜索（类型必填）→ 选季 → 存哪、怎么找 → 创建，按表单发请求，建好通知页面', async () => {
    const w = await open()
    expect(api.defaults).toHaveBeenCalledTimes(1)
    expect(current(w)).toBe('1')
    // 第一步点作品卡片就往下走，底栏没有按钮：写一句该怎么做，不留一条空栏
    expect(w.find('[data-test="step-hint"]').text()).toBe('点一部作品继续')
    await search(w, ' 绝命毒师 ')
    expect(api.catalogSearch).toHaveBeenCalledWith(
      { query: '绝命毒师', media_type: 'tv' },
      expect.any(AbortSignal),
    )
    const card = w.find('[data-work="tv:1396"]')
    expect(card.text()).toContain('绝命毒师')
    expect(card.text()).toContain('2008')
    expect(card.find('img').attributes('src')).toBe(
      'https://image.tmdb.org/t/p/w185/ggFHVNu6YYI5L9pCfOacjizRGt.jpg',
    )
    await card.trigger('click')
    await flushPromises()
    expect(api.catalogTitle).toHaveBeenCalledWith('tv', 1396, expect.any(AbortSignal))
    expect(current(w)).toBe('2')
    expect(w.find('[data-test="step-hint"]').exists()).toBe(false)
    await w.find('[data-season="1"]').trigger('click')
    await w.find('[data-test="next"]').trigger('click')
    expect(current(w)).toBe('3')
    await w.find('[data-test="submit"]').trigger('click')
    await flushPromises()
    expect(store.create).toHaveBeenCalledWith(
      expect.objectContaining({
        media_type: 'tv',
        tmdb_id: 1396,
        title: '绝命毒师',
        selection: { mode: 'explicit', seasons: [1], include_specials: false },
        target: { binding_id: 'binding_115', root_id: '2345' },
        lifecycle: 'active',
        run_immediately: true,
        strm_profile_id: 'profile_1',
      }),
      '绝命毒师',
    )
    expect(w.emitted('created')![0][0]).toMatchObject({
      subscription: { subscription_id: 'sub_new' },
    })
  })

  it('电影跳过选范围；先暂停时不能勾「立即运行」', async () => {
    api.catalogSearch.mockResolvedValue({
      items: [
        makeCatalogTitle({
          id: 438631,
          media_type: 'movie',
          name: null,
          title: '沙丘',
          release_date: '2021-09-15',
          first_air_date: null,
          seasons: null,
        }),
      ],
      next_cursor: null,
      total: null,
    })
    const w = await open()
    await w.find('[data-search-type="movie"]').trigger('click')
    await search(w, '沙丘')
    expect(api.catalogSearch.mock.calls[0][0]).toMatchObject({ media_type: 'movie' })
    await w.find('[data-work="movie:438631"]').trigger('click')
    await flushPromises()
    expect(current(w)).toBe('3')
    expect(api.catalogTitle).not.toHaveBeenCalled()
    await w.find('[data-field="active"]').setValue(false)
    expect(w.find('[data-field="run_immediately"]').attributes('disabled')).toBeDefined()
    await w.find('[data-test="submit"]').trigger('click')
    await flushPromises()
    expect(store.create.mock.calls[0][0]).toMatchObject({
      media_type: 'movie',
      title: '沙丘',
      lifecycle: 'paused',
      run_immediately: false,
      selection: { mode: 'all', seasons: [], include_specials: false },
    })
  })

  it('热门：切换榜单、加载下一页；从热门选也能订', async () => {
    api.discover
      .mockResolvedValueOnce({ items: [makeRecommendation()], next_page: 2 })
      .mockResolvedValueOnce({
        items: [makeRecommendation({ id: 66732, name: '怪奇物语' })],
        next_page: null,
      })
      .mockResolvedValueOnce({ items: [], next_page: null })
    const w = await open()
    await w.find('[data-tab="discover"]').trigger('click')
    await flushPromises()
    expect(api.discover).toHaveBeenCalledWith('popular-tv', 1, expect.any(AbortSignal))
    await w.find('[data-test="discover-more"]').trigger('click')
    await flushPromises()
    expect(api.discover.mock.calls[1].slice(0, 2)).toEqual(['popular-tv', 2])
    expect(w.findAll('[data-work]')).toHaveLength(2)
    expect(w.find('[data-test="discover-more"]').exists()).toBe(false)
    await w.find('[data-collection="popular-movies"]').trigger('click')
    await flushPromises()
    expect(api.discover.mock.calls[2].slice(0, 2)).toEqual(['popular-movies', 1])
  })

  it('已经订过（409）：给出已有订阅的链接', async () => {
    store.create.mockRejectedValue(
      new ApiError('已经有同样的订阅', 409, 'SUBSCRIPTION_EXISTS', { existing_id: 'sub_1' }),
    )
    const w = await open()
    await search(w, '绝命毒师')
    await w.find('[data-work="tv:1396"]').trigger('click')
    await flushPromises()
    await w.find('[data-test="next"]').trigger('click')
    await w.find('[data-test="submit"]').trigger('click')
    await flushPromises()
    const link = w.find('[data-test="existing"]').findComponent(RouterLinkStub)
    expect(link.props('to')).toBe('/admin/subscriptions/sub_1')
    expect(w.emitted('created')).toBeUndefined()
  })

  it('前端校验不过不发请求，标出分区；后端 422 的字段也标到分区', async () => {
    api.defaults.mockResolvedValue(makeDefaults({ target: null }))
    const w = await open()
    await search(w, '绝命毒师')
    await w.find('[data-work="tv:1396"]').trigger('click')
    await flushPromises()
    await w.find('[data-test="next"]').trigger('click')
    await w.find('[data-test="submit"]').trigger('click')
    await flushPromises()
    expect(store.create).not.toHaveBeenCalled()
    expect(w.find('[data-section="target"]').classes()).toContain('is-invalid')

    wrapper?.unmount()
    api.defaults.mockResolvedValue(makeDefaults())
    store.create.mockRejectedValue(
      new ApiError('填写的内容不符合要求', 422, 'VALIDATION_ERROR', {
        fields: [{ loc: ['body', 'schedule', 'cron'], type: 'value_error' }],
      }),
    )
    const v = await open()
    await search(v, '绝命毒师')
    await v.find('[data-work="tv:1396"]').trigger('click')
    await flushPromises()
    await v.find('[data-test="next"]').trigger('click')
    await v.find('[data-test="submit"]').trigger('click')
    await flushPromises()
    expect(v.find('[data-section="schedule"]').classes()).toContain('is-invalid')
    expect(v.find('[data-test="submit-error"]').text()).toContain('填写的内容不符合要求')
  })

  it('作品卡片和选中的作品优先用后端给的海报地址（poster_url，#351）', async () => {
    api.catalogSearch.mockResolvedValueOnce({
      items: [makeCatalogTitle({ poster_url: '/poster_cache/tmdb/bb.jpg' })],
      next_cursor: null,
      total: null,
    })
    api.catalogTitle.mockResolvedValueOnce(
      makeCatalogTitle({ poster_url: '/poster_cache/tmdb/bb.jpg' }),
    )
    const w = await open()
    await search(w, '绝命毒师')
    expect(w.find('[data-work="tv:1396"] img').attributes('src')).toBe('/poster_cache/tmdb/bb.jpg')
    await w.find('[data-work="tv:1396"]').trigger('click')
    await flushPromises()
    expect(w.find('.nsd-picked img').attributes('src')).toBe('/poster_cache/tmdb/bb.jpg')
  })

  it('搜索出错（如 TMDB 没配置）写「搜索失败」和原因，不和「没搜到」混在一起；再搜一次成功就收掉', async () => {
    // 对临时库真后端：没配 TMDB 时 /catalog/search 回 502 UPSTREAM_ERROR（integrations/media_workflows/tmdb.py）
    api.catalogSearch.mockRejectedValueOnce(
      new ApiError('TMDB 未返回可核验的结果', 502, 'UPSTREAM_ERROR'),
    )
    const w = await open()
    await search(w, '绝命毒师')
    const alert = w.find('[role="alert"]')
    expect(alert.text()).toBe('搜索失败：TMDB 未返回可核验的结果')
    expect(w.text()).not.toContain('没搜到')
    await search(w, '绝命毒师')
    expect(w.find('[role="alert"]').exists()).toBe(false)
    expect(w.find('[data-work="tv:1396"]').exists()).toBe(true)
  })

  it('结果未知：提示没收到结果，可以再点一次', async () => {
    const intent = createIntent({ method: 'POST', path: '/x', description: '新建订阅：绝命毒师' })
    store.create.mockRejectedValueOnce(new WriteOutcomeUnknownError(intent, new Error('断网')))
    const w = await open()
    await search(w, '绝命毒师')
    await w.find('[data-work="tv:1396"]').trigger('click')
    await flushPromises()
    await w.find('[data-test="next"]').trigger('click')
    await w.find('[data-test="submit"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="submit-error"]').text()).toContain('没收到结果')
    expect(w.find('[data-test="submit"]').attributes('disabled')).toBeUndefined()
    await w.find('[data-test="submit"]').trigger('click')
    await flushPromises()
    expect(store.create).toHaveBeenCalledTimes(2)
    expect(w.emitted('created')).toHaveLength(1)
  })
})
