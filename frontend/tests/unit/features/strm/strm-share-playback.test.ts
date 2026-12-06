import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, toRefs } from 'vue'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'
import { makeReceivedCopy } from '../../../fixtures/media/strm'

const { strmIntents } =
  await vi.importActual<typeof import('@/features/strm/api')>('@/features/strm/api')
const api = { ...strmIntents, recentReceives: vi.fn(), send: vi.fn() }
vi.mock('@/features/strm/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/strm/api')>()),
  useStrmApi: () => api,
}))
const dirs = { cloudAccounts: vi.fn() }
vi.mock('@/api/media/directories', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/directories')>()),
  useMediaDirectoriesApi: () => dirs,
}))
const forgetPending = vi.fn()
vi.mock('@/api/media/request', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/request')>()),
  forgetPending: (key: string) => forgetPending(key),
}))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
const share = reactive({ available: true, reason: null as string | null })
const useFakeCaps = defineStore('caps-strm-share-test', () => ({
  ...toRefs(reactive({ status: 'available', available: true })),
  load: vi.fn().mockResolvedValue(undefined),
  refresh: vi.fn().mockResolvedValue(undefined),
  feature: (name: string) =>
    name === 'share_playback'
      ? { ...share, actions: [] }
      : { available: true, reason: null, actions: [] },
}))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const { default: SharePlayback } = await import('@/features/strm/components/StrmSharePlayback.vue')
const { default: JobDrawer } = await import('@/features/tasks/components/JobDrawer.vue')

const A115 = makeCloudAccount({ binding_id: 'b115' })
const QUARK = makeCloudAccount({ binding_id: 'bq', provider_id: 'quark', name: '夸克' })
const C1 = makeReceivedCopy({
  copy_id: 'c1',
  binding_id: 'b115',
  source_id: 's1',
  name: 'Show.S01E01.mkv',
  size: 2_147_483_648,
  state: 'ready',
})
const C2 = makeReceivedCopy({
  copy_id: 'c2',
  binding_id: 'bq',
  source_id: 's2',
  name: 'Movie.mkv',
  state: 'deleting',
})
const page = (items: unknown[], next_cursor: string | null = null) => ({ items, next_cursor })
const receipt = (created = true) => ({ job_id: 'j', state: 'queued', revision: 1, created })

let wrapper: VueWrapper | null = null
async function mountIt() {
  wrapper = mount(SharePlayback, { global: { stubs: { JobDrawer: true } } })
  await flushPromises()
  return wrapper
}
const row = (w: VueWrapper, id: string) => w.find(`[data-copy="${id}"]`)
const sent = () => api.send.mock.calls.map(([i]) => [i.method, i.path])

describe('STRM 分享播放', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    for (const fn of [api.recentReceives, api.send, dirs.cloudAccounts]) fn.mockReset()
    Object.assign(share, { available: true, reason: null })
    api.recentReceives.mockResolvedValue(page([C1, C2]))
    dirs.cloudAccounts.mockResolvedValue([A115, QUARK])
    confirm.mockResolvedValue(true)
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('最近接收：文件名、大小、账号、状态、最近播放时间', async () => {
    const w = await mountIt()
    expect(api.recentReceives).toHaveBeenCalledWith({ limit: 50 }, expect.anything())
    const first = row(w, 'c1').text()
    expect(first).toContain('Show.S01E01.mkv')
    expect(first).toContain('2.00 GB')
    expect(first).toContain('115 · 115 主账号')
    expect(first).toContain('可以播放')
    expect(first).toContain('最近播放')
    expect(row(w, 'c2').text()).toContain('正在清理')
    expect(row(w, 'c2').text()).toContain('夸克 · 夸克')
  })

  it('按账号筛：换账号从头读', async () => {
    const w = await mountIt()
    await w.find('[data-filter="account"]').setValue('bq')
    await flushPromises()
    expect(api.recentReceives).toHaveBeenLastCalledWith(
      { limit: 50, binding_id: 'bq' },
      expect.anything(),
    )
  })

  it('加载更多：接着游标读（游标带着账号筛选）', async () => {
    api.recentReceives.mockResolvedValueOnce(page([C1], 'cur1')).mockResolvedValueOnce(page([C2]))
    const w = await mountIt()
    await w.find('.m-load-more button').trigger('click')
    await flushPromises()
    expect(api.recentReceives).toHaveBeenLastCalledWith(
      { limit: 50, cursor: 'cur1' },
      expect.anything(),
    )
    expect(w.findAll('[data-copy]')).toHaveLength(2)
  })

  it('正在加载更多时换了账号：旧账号的下一页不追加', async () => {
    let slow: (v: unknown) => void = () => undefined
    api.recentReceives.mockResolvedValueOnce(page([C1], 'cur1'))
    const w = await mountIt()
    api.recentReceives
      .mockImplementationOnce(() => new Promise((resolve) => (slow = resolve)))
      .mockResolvedValueOnce(page([C2]))
    await w.find('.m-load-more button').trigger('click')
    await w.find('[data-filter="account"]').setValue('bq')
    await flushPromises()
    slow(page([makeReceivedCopy({ copy_id: 'old' })]))
    await flushPromises()
    expect(w.findAll('[data-copy]').map((n) => n.attributes('data-copy'))).toEqual(['c2'])
  })

  it('撤销授权：先确认（写明链接作废、本机 STRM 删掉），取消不发；撤销后重新读', async () => {
    api.send.mockResolvedValueOnce({ source_id: 's1' })
    const w = await mountIt()
    confirm.mockResolvedValueOnce(false)
    await row(w, 'c1').find('[data-action="revoke"]').trigger('click')
    await flushPromises()
    expect(api.send).not.toHaveBeenCalled()
    expect(confirm.mock.calls[0][0].message).toContain('STRM 链接马上作废')
    await row(w, 'c1').find('[data-action="revoke"]').trigger('click')
    await flushPromises()
    expect(sent()).toEqual([['DELETE', '/api/media/share-playback/grants/s1']])
    expect(toast.success).toHaveBeenCalledWith('已撤销「Show.S01E01.mkv」的播放授权')
    expect(api.recentReceives).toHaveBeenCalledTimes(2)
  })

  it('重签：先确认，换新的 STRM 文件；账号身份变了时说明', async () => {
    api.send
      .mockResolvedValueOnce({ items: [] })
      .mockRejectedValueOnce(new ApiError('x', 409, 'ACCOUNT_IDENTITY_CHANGED', {}))
    const w = await mountIt()
    await row(w, 'c1').find('[data-action="reissue"]').trigger('click')
    await flushPromises()
    expect(sent()).toEqual([['POST', '/api/media/share-playback/grants/s1/reissue']])
    expect(toast.success).toHaveBeenCalledWith(
      '已重签「Show.S01E01.mkv」：旧链接作废，换了新的 STRM 文件',
    )
    await row(w, 'c1').find('[data-action="reissue"]').trigger('click')
    await flushPromises()
    expect(toast.error).toHaveBeenLastCalledWith(
      '这个账号的身份变了，不能用它重签：到「配置 → 网盘」重新绑定后再试',
    )
  })

  it('立即清理：先确认；已经有一轮在跑时说明', async () => {
    api.send.mockResolvedValueOnce(receipt()).mockResolvedValueOnce(receipt(false))
    const w = await mountIt()
    await w.find('[data-action="cleanup"]').trigger('click')
    await flushPromises()
    expect(confirm.mock.calls[0][0].message).toContain('保留天数')
    expect(sent()).toEqual([['POST', '/api/media/share-playback/cleanup']])
    const [message, opts] = toast.success.mock.calls[0]
    expect(message).toBe('立即清理：已受理，进了队列')
    opts.action.onClick()
    await flushPromises()
    expect(w.findComponent(JobDrawer).props('jobId')).toBe('j')
    await w.find('[data-action="cleanup"]').trigger('click')
    await flushPromises()
    expect(toast.info).toHaveBeenLastCalledWith(
      '立即清理：已有任务在跑，已关联到它',
      expect.objectContaining({ action: expect.objectContaining({ label: '查看任务' }) }),
    )
  })

  it('分享播放不可用：写原因，重签点不了，撤销还能点', async () => {
    Object.assign(share, { available: false, reason: 'CREDENTIAL_UNAVAILABLE' })
    const w = await mountIt()
    expect(w.find('[data-test="share-unavailable"]').text()).toContain('凭据不可用')
    expect(row(w, 'c1').find('[data-action="reissue"]').attributes('disabled')).toBeDefined()
    expect(row(w, 'c1').find('[data-action="revoke"]').attributes('disabled')).toBeUndefined()
  })

  it('没收到结果：顶部提示，可以同请求再试；授权不在了就重新读', async () => {
    api.send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent as never, new Error('timeout'))
    })
    const w = await mountIt()
    await row(w, 'c1').find('[data-action="revoke"]').trigger('click')
    await flushPromises()
    expect(w.find('.m-unknown-outcome').text()).toContain('撤销分享播放授权：Show.S01E01.mkv')
    api.send.mockRejectedValueOnce(new ApiError('gone', 404, 'NOT_FOUND', {}))
    await w.find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    expect(toast.error).toHaveBeenLastCalledWith('这个授权已经不在了，已经重新读取')
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('没收到结果、不再试：忘掉这个请求，重新读取', async () => {
    api.send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent as never, new Error('timeout'))
    })
    const w = await mountIt()
    await w.find('[data-action="cleanup"]').trigger('click')
    await flushPromises()
    api.recentReceives.mockClear()
    await w.find('button[data-action="dismiss"]').trigger('click')
    await flushPromises()
    expect(forgetPending).toHaveBeenCalledTimes(1)
    expect(api.recentReceives).toHaveBeenCalledTimes(1)
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('空的、读失败各有说明', async () => {
    api.recentReceives.mockResolvedValueOnce(page([]))
    const empty = await mountIt()
    expect(empty.find('[data-test="no-receives"]').text()).toContain('还没有接收过')
    empty.unmount()
    api.recentReceives.mockRejectedValueOnce(new ApiError('boom', 500, 'INTERNAL_ERROR', {}))
    const failed = await mountIt()
    expect(failed.find('[data-test="load-error"]').exists()).toBe(true)
  })
})
