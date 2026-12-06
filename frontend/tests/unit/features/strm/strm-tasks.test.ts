import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { makeCloudAccount, makeStrmProfile } from '../../../fixtures/media/subscriptions'
import type { StrmTaskView } from '@/types/media'
import { makeStrmConfigView, makeStrmTask } from '../../../fixtures/media/strm'

const { strmIntents } =
  await vi.importActual<typeof import('@/features/strm/api')>('@/features/strm/api')
const api = {
  ...strmIntents,
  tasks: vi.fn(),
  task: vi.fn(),
  profiles: vi.fn(),
  artifacts: vi.fn(),
  history: vi.fn(),
  send: vi.fn(),
}
vi.mock('@/features/strm/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/strm/api')>()),
  useStrmApi: () => api,
}))
const dirs = { cloudAccounts: vi.fn() }
const system = { config: vi.fn() }
vi.mock('@/api/media/system', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/system')>()),
  useMediaSystemApi: () => system,
}))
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

const { default: StrmTasks } = await import('@/features/strm/components/StrmTasks.vue')
const { default: StrmTaskEditor } = await import('@/features/strm/components/StrmTaskEditor.vue')
const { default: JobDrawer } = await import('@/features/tasks/components/JobDrawer.vue')

const TASK = makeStrmTask({
  task_id: 't1',
  name: '115 电影',
  last_state: 'succeeded',
  path_mappings: [
    { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
    { mapping_id: 'm2', cloud_root_id: '77', output_root: '/strm/docs', enabled: false },
    { mapping_id: 'm3', cloud_root_id: '78', output_root: '/strm/kids', enabled: false },
  ],
})
const PROFILE = makeStrmProfile({
  profile_id: 'p1',
  name: '115 电影',
  mapping_set_id: 't1',
  cloud_root_id: '2345',
  output_root: '/strm/movies',
  revision: 5,
})
const receipt = (created = true) => ({
  job_id: 'job_1',
  state: 'queued',
  attempt_no: 1,
  revision: 1,
  created,
})

// 抽屉本身另有单测：这里只要它把内容画出来（不传送到 body）
const DrawerStub = {
  props: { open: Boolean, title: String },
  template: `<div v-if="open" data-test="drawer"><h3>{{ title }}</h3><slot /></div>`,
}

let wrapper: VueWrapper | null = null
async function mountIt() {
  wrapper = mount(StrmTasks, {
    global: {
      stubs: {
        JobDrawer: true,
        StrmTaskEditor: true,
        Drawer: DrawerStub,
        RouterLink: RouterLinkStub,
      },
    },
  })
  await flushPromises()
  return wrapper
}
const row = (w: VueWrapper, id = 't1') => w.find(`[data-task="${id}"]`)
const mapping = (w: VueWrapper, id: string) => row(w).find(`[data-mapping="${id}"]`)
const sentBodies = () =>
  api.send.mock.calls.map(([intent]) => [intent.method, intent.path, intent.body])
describe('STRM 任务列表', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    for (const fn of [
      api.tasks,
      api.task,
      api.profiles,
      api.artifacts,
      api.send,
      dirs.cloudAccounts,
      system.config,
    ]) {
      fn.mockReset()
    }
    api.tasks.mockResolvedValue({ items: [TASK], next_cursor: null, total: 1 })
    api.task.mockResolvedValue(TASK)
    api.profiles.mockResolvedValue({ items: [PROFILE], next_cursor: null, total: 1 })
    api.artifacts.mockResolvedValue({ items: [], next_cursor: null, total: 1234 })
    dirs.cloudAccounts.mockResolvedValue([makeCloudAccount({ default_root_id: '2345' })])
    confirm.mockResolvedValue(true)
    system.config.mockResolvedValue(makeStrmConfigView())
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('一个任务一行：账号、定时、上次结果；每条映射写云盘目录 → 输出目录和产物数', async () => {
    const w = await mountIt()
    const head = row(w).find('.st-task-head')
    expect(head.text()).toContain('115 电影')
    expect(head.text()).toContain('115 · 115 主账号')
    expect(head.text()).toContain('每 6 小时（Asia/Shanghai）')
    expect(head.text()).toContain('完成')
    expect(mapping(w, 'm1').text()).toContain('账号默认目录（ID 2345）')
    expect(mapping(w, 'm1').text()).toContain('/strm/movies')
    expect(mapping(w, 'm1').find('[data-test="artifact-count"]').text()).toBe('产物 1,234')
    expect(api.artifacts).toHaveBeenCalledWith({ profile_id: 'p1', limit: 1 })
    // 产物数链到产物页，按这条映射的配置筛
    expect(mapping(w, 'm1').findComponent(RouterLinkStub).props('to')).toEqual({
      name: 'strm-artifacts',
      query: { profile: 'p1' },
    })
    expect(mapping(w, 'm3').findComponent(RouterLinkStub).exists()).toBe(false)
    // 还没有 profile 的映射（没保存成功过）不能单独运行
    for (const action of ['full', 'repair']) {
      expect(
        mapping(w, 'm3').find(`[data-action="${action}"]`).attributes('disabled'),
      ).toBeDefined()
    }
  })

  it('停用只是不定时：还能立即运行；没有开着的映射时不能运行', async () => {
    api.tasks.mockResolvedValue({
      items: [
        { ...TASK, enabled: false },
        makeStrmTask({
          task_id: 't2',
          name: '全关着',
          path_mappings: [
            { mapping_id: 'm1', cloud_root_id: '9', output_root: '/strm/x', enabled: false },
          ],
        }),
      ],
      next_cursor: null,
      total: 2,
    })
    const w = await mountIt()
    expect(row(w).find('.st-meta').text()).toContain('已停用，不定时运行')
    expect(row(w).find('[data-action="run"]').attributes('disabled')).toBeUndefined()
    expect(row(w, 't2').find('[data-action="run"]').attributes('disabled')).toBeDefined()
  })

  it('没有任务时说明，可以新建', async () => {
    api.tasks.mockResolvedValue({ items: [], next_cursor: null, total: 0 })
    const w = await mountIt()
    expect(w.find('[data-test="no-tasks"]').exists()).toBe(true)
  })

  it('立即运行：开着的映射跑全量；回执只说进了队列，带「查看任务」；已有一轮时说已关联', async () => {
    api.send.mockResolvedValueOnce(receipt()).mockResolvedValueOnce(receipt(false))
    const w = await mountIt()
    await row(w).find('[data-action="run"]').trigger('click')
    await flushPromises()
    expect(sentBodies()).toEqual([
      ['POST', '/api/media/strm-tasks/t1/runs', { expected_revision: 3 }],
    ])
    // 202 只是受理：不说「开始运行」（调度暂停时会一直排着）
    const [message, opts] = toast.success.mock.calls[0]
    expect(message).toBe('运行「115 电影」：已受理，进了队列')
    expect(opts.action.label).toBe('查看任务')
    opts.action.onClick()
    await flushPromises()
    expect(w.findComponent(JobDrawer).props('jobId')).toBe('job_1')
    expect(api.task).toHaveBeenCalledWith('t1')
    await row(w).find('[data-action="run"]').trigger('click')
    await flushPromises()
    expect(toast.info).toHaveBeenLastCalledWith(
      '运行「115 电影」：已有任务在跑，已关联到它',
      expect.objectContaining({ action: expect.objectContaining({ label: '查看任务' }) }),
    )
  })

  it('映射单独跑全量、修复：用这条映射的 profile 和它的版本', async () => {
    api.send.mockResolvedValue(receipt())
    const w = await mountIt()
    await mapping(w, 'm1').find('[data-action="full"]').trigger('click')
    await flushPromises()
    await mapping(w, 'm1').find('[data-action="repair"]').trigger('click')
    await flushPromises()
    expect(sentBodies()).toEqual([
      ['POST', '/api/media/strm-profiles/p1/runs', { expected_revision: 5, mode: 'full' }],
      ['POST', '/api/media/strm-profiles/p1/runs', { expected_revision: 5, mode: 'repair' }],
    ])
    expect(toast.success.mock.calls.map(([m, o]) => [m, o?.action?.label])).toEqual([
      ['全量生成「115 电影 · 映射 1」：已受理，进了队列', '查看任务'],
      ['修复「115 电影 · 映射 1」：已受理，进了队列', '查看任务'],
    ])
  })

  it('关着的映射不能全量生成（后端只给开着的跑），修复可以', async () => {
    api.profiles.mockResolvedValue({
      items: [
        PROFILE,
        makeStrmProfile({
          profile_id: 'p2',
          mapping_set_id: 't1',
          cloud_root_id: '77',
          output_root: '/strm/docs',
          enabled: false,
        }),
      ],
      next_cursor: null,
      total: 2,
    })
    const w = await mountIt()
    expect(mapping(w, 'm2').find('[data-action="full"]').attributes('disabled')).toBeDefined()
    expect(mapping(w, 'm2').find('[data-action="repair"]').attributes('disabled')).toBeUndefined()
  })

  it('开关：整个任务、单条映射（整张映射表一起提交）', async () => {
    // 假后端：存下改过的任务，重新读取时给最新的
    let current = TASK
    api.tasks.mockImplementation(async () => ({ items: [current], next_cursor: null, total: 1 }))
    api.send.mockImplementation(async (intent: { body: Record<string, unknown> }) => {
      const { expected_revision, ...changes } = intent.body
      current = { ...current, ...changes, revision: (expected_revision as number) + 1 }
      return current
    })
    const w = await mountIt()
    await mapping(w, 'm2').find('[data-action="toggle-mapping"]').setValue(true)
    await flushPromises()
    const [, , body] = sentBodies()[0] as [
      string,
      string,
      { path_mappings: Array<{ enabled: boolean }> },
    ]
    // 只动这一条
    expect(body.path_mappings.map((m) => m.enabled)).toEqual([true, true, false])
    await row(w).find('[data-action="toggle-task"]').setValue(false)
    await flushPromises()
    expect(sentBodies()[1]).toEqual([
      'PATCH',
      '/api/media/strm-tasks/t1',
      { expected_revision: 4, enabled: false },
    ])
  })

  it('归档先确认，取消就不发；归档后从列表去掉', async () => {
    api.send.mockResolvedValueOnce({ ...TASK, archived: true })
    const w = await mountIt()
    confirm.mockResolvedValueOnce(false)
    await row(w).find('[data-action="archive"]').trigger('click')
    await flushPromises()
    expect(api.send).not.toHaveBeenCalled()
    api.tasks.mockResolvedValue({ items: [], next_cursor: null, total: 0 })
    await row(w).find('[data-action="archive"]').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(confirm.mock.calls[1][0].message).toContain('已经生成的 STRM 文件不删')
    expect(sentBodies()).toEqual([
      ['DELETE', '/api/media/strm-tasks/t1?expected_revision=3', undefined],
    ])
    expect(row(w).exists()).toBe(false)
  })

  it('被别处改过：重新读取并提示再操作一次；运行中不能改', async () => {
    api.send
      .mockRejectedValueOnce(new ApiError('版本已变化', 409, 'REVISION_CONFLICT', {}))
      .mockRejectedValueOnce(
        new ApiError('请先停止运行中的 STRM 任务', 409, 'JOB_ALREADY_ACTIVE', {}),
      )
    const w = await mountIt()
    await row(w).find('[data-action="toggle-task"]').setValue(false)
    await flushPromises()
    expect(api.tasks).toHaveBeenCalledTimes(2)
    expect(toast.error).toHaveBeenLastCalledWith('刚被别处改过，已经重新读取，请再操作一次')
    // 没改成：开关摆回去
    expect((row(w).find('[data-action="toggle-task"]').element as HTMLInputElement).checked).toBe(
      true,
    )
    await row(w).find('[data-action="toggle-task"]').setValue(false)
    await flushPromises()
    expect(toast.error).toHaveBeenLastCalledWith('有一轮生成在排队或在跑，等它跑完再操作')
  })

  it('没收到结果：顶部提示，再试发同一个请求；不再试就重新读取', async () => {
    api.send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent as never, new Error('timeout'))
    })
    api.send.mockResolvedValueOnce(receipt())
    const w = await mountIt()
    await row(w).find('[data-action="run"]').trigger('click')
    await flushPromises()
    expect(w.find('.m-unknown-outcome').text()).toContain('运行 STRM 任务：115 电影')
    await w.find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    const [first, second] = api.send.mock.calls.map(([intent]) => intent)
    expect(second).toBe(first)
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('运行记录：抽屉里列这个任务的运行', async () => {
    api.history.mockResolvedValue({ items: [], next_cursor: null, total: 0 })
    const w = await mountIt()
    await row(w).find('[data-action="history"]').trigger('click')
    await flushPromises()
    expect(api.history).toHaveBeenCalledWith('t1', { cursor: null, limit: 20 }, expect.anything())
    expect(w.find('[data-test="task-history"]').text()).toContain('还没跑过')
  })

  describe('新建和编辑', () => {
    const editor = (w: VueWrapper) => w.findComponent(StrmTaskEditor)
    const editorProps = (w: VueWrapper) =>
      editor(w).props() as {
        open: boolean
        task: { task_id: string; revision: number } | null
        defaults: unknown
        error: string | null
        serverErrors: Record<string, string>
        busy: boolean
      }
    const DEFINITION = {
      name: '115 剧集',
      binding_id: 'binding_115',
      base_url: '',
      enabled: true,
      schedule: { enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' },
      path_mappings: [
        { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/tv', enabled: true },
      ],
      postprocess: { emby_refresh: false, notify: false },
      task_timeout_seconds: null,
    }

    it('新建：头上和空列表都有按钮；表单带上全局的默认地址和超时；建好关掉、列表多一条', async () => {
      // 假后端：建好以后列表里有它
      let list: StrmTaskView[] = []
      api.tasks.mockImplementation(async () => ({ items: list, next_cursor: null, total: 0 }))
      const w = await mountIt()
      expect(w.find('[data-test="no-tasks"] [data-action="new-task"]').exists()).toBe(true)
      await w.find('.st-head [data-action="new-task"]').trigger('click')
      expect(editorProps(w)).toMatchObject({
        open: true,
        task: null,
        defaults: { base_url: 'http://10.0.0.2:8000', timeout_seconds: 10800 },
      })
      const created = makeStrmTask({ task_id: 't9', name: '115 剧集', revision: 1 })
      api.send.mockImplementationOnce(async () => {
        list = [created]
        return created
      })
      editor(w).vm.$emit('save', { kind: 'create', definition: DEFINITION })
      await flushPromises()
      expect(sentBodies()).toEqual([['POST', '/api/media/strm-tasks', DEFINITION]])
      expect(editorProps(w).open).toBe(false)
      expect(toast.success).toHaveBeenCalledWith('已新建「115 剧集」，点「立即运行」开始生成')
      expect(row(w, 't9').exists()).toBe(true)
    })

    it('编辑：只交改过的字段，带这个任务的版本；改了播放地址提示跑修复', async () => {
      const w = await mountIt()
      await row(w).find('[data-action="edit"]').trigger('click')
      expect(editorProps(w).task?.task_id).toBe('t1')
      api.send.mockResolvedValueOnce({ ...TASK, base_url: 'http://10.0.0.9', revision: 4 })
      editor(w).vm.$emit('save', { kind: 'update', changes: { base_url: 'http://10.0.0.9' } })
      await flushPromises()
      expect(sentBodies()).toEqual([
        [
          'PATCH',
          '/api/media/strm-tasks/t1',
          { expected_revision: 3, base_url: 'http://10.0.0.9' },
        ],
      ])
      expect(editorProps(w).open).toBe(false)
      expect(toast.success).toHaveBeenCalledWith('「115 电影」已保存')
      expect(toast.info).toHaveBeenCalledWith(
        '改了播放地址：在映射上点「修复」才会重写已经生成的文件',
      )
    })

    it('版本冲突：重新读取，表单留着并说明；再保存用最新的版本', async () => {
      let current = TASK
      api.tasks.mockImplementation(async () => ({ items: [current], next_cursor: null, total: 1 }))
      const w = await mountIt()
      await row(w).find('[data-action="edit"]').trigger('click')
      current = { ...TASK, revision: 4 }
      api.send.mockRejectedValueOnce(new ApiError('版本已变化', 409, 'REVISION_CONFLICT', {}))
      editor(w).vm.$emit('save', { kind: 'update', changes: { name: '新名字' } })
      await flushPromises()
      expect(editorProps(w).open).toBe(true)
      expect(editorProps(w).error).toContain('刚被别处改过')
      expect(editorProps(w).task?.revision).toBe(4)
      api.send.mockResolvedValueOnce({ ...current, name: '新名字', revision: 5 })
      editor(w).vm.$emit('save', { kind: 'update', changes: { name: '新名字' } })
      await flushPromises()
      expect(sentBodies()[1]).toEqual([
        'PATCH',
        '/api/media/strm-tasks/t1',
        { expected_revision: 4, name: '新名字' },
      ])
    })

    it('后端 422 的字段对到表单；越界目录、运行中各有说法', async () => {
      const w = await mountIt()
      await row(w).find('[data-action="edit"]').trigger('click')
      const mappings = [
        { mapping_id: 'm2', cloud_root_id: '77', output_root: '/x', enabled: true },
        { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
      ]
      api.send
        .mockRejectedValueOnce(
          new ApiError('请求字段不符合合同', 422, 'VALIDATION_ERROR', {
            fields: [{ loc: ['body', 'path_mappings', 1, 'output_root'], type: 'string_too_long' }],
          }),
        )
        .mockRejectedValueOnce(
          new ApiError(
            'STRM path is outside the approved output root',
            422,
            'PATH_OUTSIDE_ALLOWED_ROOT',
            {},
          ),
        )
        .mockRejectedValueOnce(
          new ApiError('请先停止运行中的 STRM 任务', 409, 'JOB_ALREADY_ACTIVE', {}),
        )
      const save = async () => {
        editor(w).vm.$emit('save', { kind: 'update', changes: { path_mappings: mappings } })
        await flushPromises()
      }
      await save()
      expect(Object.keys(editorProps(w).serverErrors)).toEqual(['mapping:m1:output_root'])
      expect(editorProps(w).error).toBe('有几项填得不对，看上面标红的地方')
      await save()
      expect(editorProps(w).error).toContain('MEDIA_STRM_ALLOWED_ROOTS')
      expect(editorProps(w).serverErrors).toEqual({})
      await save()
      expect(editorProps(w).error).toBe('这个任务有一轮在排队或在跑，等它跑完再保存')
      expect(editorProps(w).open).toBe(true)
      // 关掉再打开：上次的错不再显示
      editor(w).vm.$emit('close')
      await flushPromises()
      expect(editorProps(w).open).toBe(false)
      await row(w).find('[data-action="edit"]').trigger('click')
      expect(editorProps(w)).toMatchObject({ open: true, error: null, serverErrors: {} })
    })

    it('保存后重新读取失败：列表先按返回的任务更新', async () => {
      const w = await mountIt()
      await row(w).find('[data-action="edit"]').trigger('click')
      api.tasks.mockRejectedValue(new ApiError('boom', 500, 'INTERNAL_ERROR', {}))
      api.send.mockResolvedValueOnce({ ...TASK, name: '115 电影 4K', revision: 4 })
      editor(w).vm.$emit('save', { kind: 'update', changes: { name: '115 电影 4K' } })
      await flushPromises()
      expect(row(w).find('.st-name').text()).toBe('115 电影 4K')
      expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('重新读取失败'))
    })

    it('没收到结果：关掉表单，顶部可以用同一个请求再试', async () => {
      const w = await mountIt()
      await w.find('.st-head [data-action="new-task"]').trigger('click')
      api.send.mockImplementationOnce(async (intent: { state: string }) => {
        intent.state = 'unknown'
        throw new WriteOutcomeUnknownError(intent as never, new Error('timeout'))
      })
      editor(w).vm.$emit('save', { kind: 'create', definition: DEFINITION })
      await flushPromises()
      expect(editorProps(w).open).toBe(false)
      expect(w.find('.m-unknown-outcome').text()).toContain('新建 STRM 任务：115 剧集')
    })

    it('全局设置没读到：列表照常，表单不带默认值；编辑中的任务被归档了就关掉表单', async () => {
      system.config.mockRejectedValueOnce(new ApiError('boom', 500, 'INTERNAL_ERROR', {}))
      const w = await mountIt()
      expect(row(w).exists()).toBe(true)
      await row(w).find('[data-action="edit"]').trigger('click')
      expect(editorProps(w).defaults).toBeNull()
      // 别处归档了：保存时冲突，重读后列表里没有它了
      api.tasks.mockResolvedValue({ items: [], next_cursor: null, total: 0 })
      api.send.mockRejectedValueOnce(new ApiError('版本已变化', 409, 'REVISION_CONFLICT', {}))
      editor(w).vm.$emit('save', { kind: 'update', changes: { name: 'x' } })
      await flushPromises()
      expect(editorProps(w).open).toBe(false)
      expect(toast.warn).toHaveBeenCalledWith('这个任务已经不在了（可能被归档了）')
    })
  })

  describe('其他生成配置', () => {
    // 订阅用的（不属于任务）、原来的任务归档了留下的
    const SUB = makeStrmProfile({
      profile_id: 'p9',
      name: '订阅 STRM',
      mapping_set_id: null,
      cloud_root_id: '0',
      output_root: '/strm/subs',
      mode: 'organized',
      revision: 2,
      last_outcome: 'succeeded',
    })
    const LEFT = makeStrmProfile({
      profile_id: 'p8',
      name: '旧任务',
      mapping_set_id: 'strm_task_gone',
      cloud_root_id: '66',
      output_root: '/strm/old',
      enabled: false,
      last_outcome: 'TASK_TIMEOUT',
    })
    const section = (w: VueWrapper) => w.find('[data-test="loose-profiles"]')
    const loose = (w: VueWrapper, id: string) => section(w).find(`[data-profile="${id}"]`)
    beforeEach(() => {
      api.profiles.mockResolvedValue({
        items: [PROFILE, SUB, LEFT],
        next_cursor: null,
        total: 3,
      })
    })

    it('列出不属于任何任务的：名称、账号、目录、模式、上次结果，写明是哪来的', async () => {
      const w = await mountIt()
      expect(
        section(w)
          .findAll('[data-profile]')
          .map((n) => n.attributes('data-profile')),
      ).toEqual(['p9', 'p8'])
      const sub = loose(w, 'p9').text()
      expect(sub).toContain('订阅 STRM')
      expect(sub).toContain('115 · 115 主账号')
      expect(sub).toContain('根目录')
      expect(sub).toContain('/strm/subs')
      expect(sub).toContain('按整理结果')
      expect(sub).toContain('不属于任何任务（例如订阅用的）')
      expect(sub).toContain('完成')
      const left = loose(w, 'p8').text()
      expect(left).toContain('原来的任务已经归档')
      expect(left).toContain('原样')
      expect(left).toContain('已停用')
      expect(left).toContain('超时')
    })

    it('全量要开着，修复都能跑；用这个配置的版本', async () => {
      api.send.mockResolvedValue(receipt())
      const w = await mountIt()
      expect(loose(w, 'p8').find('[data-action="full"]').attributes('disabled')).toBeDefined()
      await loose(w, 'p9').find('[data-action="full"]').trigger('click')
      await flushPromises()
      await loose(w, 'p8').find('[data-action="repair"]').trigger('click')
      await flushPromises()
      expect(sentBodies()).toEqual([
        ['POST', '/api/media/strm-profiles/p9/runs', { expected_revision: 2, mode: 'full' }],
        ['POST', '/api/media/strm-profiles/p8/runs', { expected_revision: 1, mode: 'repair' }],
      ])
      expect(toast.success.mock.calls.map(([m]) => m)).toEqual([
        '全量生成「订阅 STRM」：已受理，进了队列',
        '修复「旧任务」：已受理，进了队列',
      ])
    })

    it('归档先确认（写明订阅会受影响），取消不发；归档后从列表去掉', async () => {
      api.send.mockResolvedValueOnce({})
      const w = await mountIt()
      confirm.mockResolvedValueOnce(false)
      await loose(w, 'p9').find('[data-action="archive"]').trigger('click')
      await flushPromises()
      expect(api.send).not.toHaveBeenCalled()
      expect(confirm.mock.calls[0][0].message).toContain('订阅')
      api.profiles.mockResolvedValue({ items: [PROFILE, LEFT], next_cursor: null, total: 2 })
      await loose(w, 'p9').find('[data-action="archive"]').trigger('click')
      await flushPromises()
      expect(sentBodies()).toEqual([
        ['DELETE', '/api/media/strm-profiles/p9?expected_revision=2', undefined],
      ])
      expect(loose(w, 'p9').exists()).toBe(false)
    })

    it('都属于任务时不显示这一块', async () => {
      api.profiles.mockResolvedValue({ items: [PROFILE], next_cursor: null, total: 1 })
      const w = await mountIt()
      expect(section(w).exists()).toBe(false)
    })
  })
})
