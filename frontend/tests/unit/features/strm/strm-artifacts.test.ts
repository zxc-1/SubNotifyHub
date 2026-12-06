import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { makeStrmProfile } from '../../../fixtures/media/subscriptions'
import { makeArtifact, makeStrmTask } from '../../../fixtures/media/strm'

const { strmIntents } =
  await vi.importActual<typeof import('@/features/strm/api')>('@/features/strm/api')
const api = {
  ...strmIntents,
  tasks: vi.fn(),
  profiles: vi.fn(),
  artifacts: vi.fn(),
  artifact: vi.fn(),
  send: vi.fn(),
}
vi.mock('@/features/strm/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/strm/api')>()),
  useStrmApi: () => api,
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

const { default: StrmArtifacts } = await import('@/features/strm/components/StrmArtifacts.vue')
const { default: JobDrawer } = await import('@/features/tasks/components/JobDrawer.vue')

const TASK = makeStrmTask({
  task_id: 't1',
  name: '115 电影',
  path_mappings: [
    { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
  ],
})
const P1 = makeStrmProfile({
  profile_id: 'p1',
  mapping_set_id: 't1',
  cloud_root_id: '2345',
  output_root: '/strm/movies',
})
const P9 = makeStrmProfile({ profile_id: 'p9', name: '订阅 STRM', mapping_set_id: null })
const A1 = makeArtifact({
  artifact_id: 'a1',
  profile_id: 'p1',
  relative_path: 'Dune (2021)/Dune (2021).strm',
  absolute_path: '/srv/strm/movies/Dune (2021)/Dune (2021).strm',
  revision: 2,
})
const A2 = makeArtifact({
  artifact_id: 'a2',
  profile_id: 'p9',
  relative_path: 'Show/S01E01.strm',
  state: 'missing',
  playback: 'revoked',
  committed_at: null,
})
const A3 = makeArtifact({ artifact_id: 'a3', profile_id: 'gone', state: 'planned' })
// 文件还在、授权被撤了或过期了
const A4 = makeArtifact({ artifact_id: 'a4', profile_id: 'p1', playback: 'revoked' })
const page = (items: unknown[], total: number, next_cursor: string | null = null) => ({
  items,
  total,
  next_cursor,
})

const Stub = { template: '<div />' }
let router: Router
let wrapper: VueWrapper | null = null
async function mountAt(url = '/admin/strm/artifacts') {
  router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/admin/strm/artifacts', component: Stub }],
  })
  await router.push(url)
  wrapper = mount(StrmArtifacts, { global: { plugins: [router], stubs: { JobDrawer: true } } })
  await flushPromises()
  return wrapper
}
const row = (w: VueWrapper, id: string) => w.find(`[data-artifact="${id}"]`)
const select = (w: VueWrapper, name: string) => w.find<HTMLSelectElement>(`[data-filter="${name}"]`)
const lastQuery = () => api.artifacts.mock.calls.at(-1)?.[0]

describe('STRM 产物', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    for (const fn of [api.tasks, api.profiles, api.artifacts, api.artifact, api.send]) {
      fn.mockReset()
    }
    api.tasks.mockResolvedValue({ items: [TASK], next_cursor: null, total: 1 })
    api.profiles.mockResolvedValue(page([P1, P9], 2))
    api.artifacts.mockResolvedValue(page([A1, A2, A3, A4], 4))
    confirm.mockResolvedValue(true)
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('一行一个产物：相对路径、状态、播放授权、生成时间、哪个配置；不显示服务器上的路径', async () => {
    const w = await mountAt()
    expect(lastQuery()).toEqual({ limit: 50 })
    const first = row(w, 'a1').text()
    expect(first).toContain('Dune (2021)/Dune (2021).strm')
    expect(first).toContain('已生成')
    expect(first).toContain('播放授权有效')
    expect(first).toContain('115 电影 · 映射 1')
    expect(row(w, 'a2').text()).toContain('文件不见了')
    // 授权只对已生成的有意义：别的状态后端一律报 revoked，不写
    expect(row(w, 'a2').find('.sa-meta').text()).not.toContain('授权')
    expect(row(w, 'a2').text()).toContain('还没生成')
    expect(row(w, 'a4').text()).toContain('授权已作废')
    expect(row(w, 'a2').text()).toContain('订阅 STRM（其他生成配置）')
    expect(row(w, 'a3').text()).toContain('已归档的生成配置')
    expect(w.text()).not.toContain('/srv/strm')
    expect(w.text()).toContain('共 4 条')
  })

  it('按地址里的配置和状态筛；改筛选重新读，地址跟着改', async () => {
    const w = await mountAt('/admin/strm/artifacts?profile=p1&state=missing')
    expect(lastQuery()).toEqual({ profile_id: 'p1', state: 'missing', limit: 50 })
    expect(select(w, 'profile').element.value).toBe('p1')
    expect(select(w, 'state').element.value).toBe('missing')
    // 配置下拉：任务的映射、其他生成配置
    expect(
      select(w, 'profile')
        .findAll('option')
        .map((o) => o.text()),
    ).toEqual(['全部生成配置', '115 电影 · 映射 1', '订阅 STRM（其他生成配置）'])
    await select(w, 'state').setValue('')
    await flushPromises()
    expect(lastQuery()).toEqual({ profile_id: 'p1', limit: 50 })
    expect(router.currentRoute.value.query).toEqual({ profile: 'p1' })
    await select(w, 'profile').setValue('p9')
    await flushPromises()
    expect(lastQuery()).toEqual({ profile_id: 'p9', limit: 50 })
    expect(router.currentRoute.value.query).toEqual({ profile: 'p9' })
    await select(w, 'state').setValue('conflict')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ profile: 'p9', state: 'conflict' })
  })

  it('加载更多：接着游标读，追加在后面', async () => {
    api.artifacts
      .mockResolvedValueOnce(page([A1], 2, 'a1'))
      .mockResolvedValueOnce(page([A2], 2, null))
    const w = await mountAt()
    await w.find('.m-load-more button').trigger('click')
    await flushPromises()
    expect(lastQuery()).toEqual({ limit: 50, cursor: 'a1' })
    expect(w.findAll('[data-artifact]').map((n) => n.attributes('data-artifact'))).toEqual([
      'a1',
      'a2',
    ])
    expect(w.find('.m-load-more button').exists()).toBe(false)
  })

  it('正在加载更多时换了筛选：旧筛选的下一页不追加', async () => {
    let slow: (v: unknown) => void = () => undefined
    api.artifacts.mockResolvedValueOnce(page([A1], 2, 'a1'))
    const w = await mountAt()
    api.artifacts
      .mockImplementationOnce(() => new Promise((resolve) => (slow = resolve)))
      .mockResolvedValueOnce(page([A3], 1))
    await w.find('.m-load-more button').trigger('click')
    await select(w, 'state').setValue('planned')
    await flushPromises()
    slow(page([A2], 2))
    await flushPromises()
    expect(w.findAll('[data-artifact]').map((n) => n.attributes('data-artifact'))).toEqual(['a3'])
  })

  it('筛选换得快：只显示最后一次的结果', async () => {
    let slow: (v: unknown) => void = () => undefined
    const w = await mountAt()
    api.artifacts
      .mockImplementationOnce(() => new Promise((resolve) => (slow = resolve)))
      .mockResolvedValueOnce(page([A2], 1))
    await select(w, 'state').setValue('committed')
    await select(w, 'state').setValue('missing')
    await flushPromises()
    slow(page([A1], 1))
    await flushPromises()
    expect(w.findAll('[data-artifact]').map((n) => n.attributes('data-artifact'))).toEqual(['a2'])
  })

  it('换播放授权：先确认，取消不发；换了以后重读这一条', async () => {
    api.send.mockResolvedValueOnce({ job_id: 'job_1', state: 'queued', revision: 1, created: true })
    api.artifact.mockResolvedValueOnce({ ...A1, state: 'missing', revision: 3 })
    const w = await mountAt()
    confirm.mockResolvedValueOnce(false)
    await row(w, 'a1').find('[data-action="rotate"]').trigger('click')
    await flushPromises()
    expect(api.send).not.toHaveBeenCalled()
    expect(confirm.mock.calls[0][0].message).toContain('旧的 STRM 链接马上作废')
    await row(w, 'a1').find('[data-action="rotate"]').trigger('click')
    await flushPromises()
    expect(api.send.mock.calls.map(([i]) => [i.method, i.path, i.body])).toEqual([
      ['POST', '/api/media/artifacts/a1/playback-grants/rotate', { expected_revision: 2 }],
    ])
    // 202 只是受理：修复排进了队列，带「查看任务」
    const [message, opts] = toast.success.mock.calls[0]
    expect(message).toBe('换授权：已受理，进了队列')
    opts.action.onClick()
    await flushPromises()
    expect(w.findComponent(JobDrawer).props('jobId')).toBe('job_1')
    expect(api.artifact).toHaveBeenCalledWith('a1')
    expect(row(w, 'a1').text()).toContain('文件不见了')
  })

  it('只有已生成、文件不见了的能换授权', async () => {
    const w = await mountAt()
    expect(row(w, 'a1').find('[data-action="rotate"]').attributes('disabled')).toBeUndefined()
    expect(row(w, 'a2').find('[data-action="rotate"]').attributes('disabled')).toBeUndefined()
    expect(row(w, 'a3').find('[data-action="rotate"]').attributes('disabled')).toBeDefined()
  })

  it('换授权失败各有说法；版本冲突时重读这一条', async () => {
    api.send
      .mockRejectedValueOnce(new ApiError('busy', 409, 'JOB_ALREADY_ACTIVE', {}))
      .mockRejectedValueOnce(new ApiError('bad', 409, 'INVALID_STATE', {}))
      .mockRejectedValueOnce(new ApiError('版本已变化', 409, 'REVISION_CONFLICT', {}))
    api.artifact.mockResolvedValue({ ...A1, revision: 7 })
    const w = await mountAt()
    const rotate = async () => {
      await row(w, 'a1').find('[data-action="rotate"]').trigger('click')
      await flushPromises()
    }
    await rotate()
    expect(toast.error).toHaveBeenLastCalledWith('这个配置有一轮生成在排队或在跑，等它跑完再换授权')
    await rotate()
    expect(toast.error).toHaveBeenLastCalledWith(
      '这个文件现在不能换授权：只有已生成或文件不见了的能换',
    )
    await rotate()
    expect(toast.error).toHaveBeenLastCalledWith('这个文件刚被改过，已经重新读取，请再操作一次')
    expect(api.artifact).toHaveBeenCalledWith('a1')
    // 再换用新版本
    api.send.mockResolvedValueOnce({ job_id: 'j', state: 'queued', revision: 1, created: true })
    await rotate()
    expect(api.send.mock.calls.at(-1)?.[0].body).toEqual({ expected_revision: 7 })
  })

  it('没收到结果：顶部提示，可以用同一个请求再试；不再试就重新读取', async () => {
    api.send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent as never, new Error('timeout'))
    })
    const w = await mountAt()
    await row(w, 'a1').find('[data-action="rotate"]').trigger('click')
    await flushPromises()
    expect(w.find('.m-unknown-outcome').text()).toContain('轮换播放授权')
    api.artifacts.mockClear()
    await w.find('button[data-action="dismiss"]').trigger('click')
    await flushPromises()
    expect(forgetPending).toHaveBeenCalled()
    expect(api.artifacts).toHaveBeenCalled()
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('空的：没有产物、筛了没有，各有说明；读失败可以重试', async () => {
    api.artifacts.mockResolvedValueOnce(page([], 0))
    const empty = await mountAt()
    expect(empty.find('[data-test="no-artifacts"]').text()).toContain('还没有产物')
    empty.unmount()
    api.artifacts.mockResolvedValueOnce(page([], 0))
    const filtered = await mountAt('/admin/strm/artifacts?state=conflict')
    expect(filtered.find('[data-test="no-artifacts"]').text()).toContain('没有符合条件的产物')
    filtered.unmount()
    api.artifacts.mockRejectedValueOnce(new ApiError('boom', 500, 'INTERNAL_ERROR', {}))
    const failed = await mountAt()
    expect(failed.find('[data-test="load-error"]').exists()).toBe(true)
    api.artifacts.mockResolvedValueOnce(page([A1], 1))
    await failed.find('[data-test="load-error"] button').trigger('click')
    await flushPromises()
    expect(row(failed, 'a1').exists()).toBe(true)
  })
})
