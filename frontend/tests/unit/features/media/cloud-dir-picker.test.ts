import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ApiError } from '@/api/errors'
import { makeCloudAccount, makeDirEntry } from '../../../fixtures/media/subscriptions'

const net = { directories: vi.fn(), cloudAccounts: vi.fn() }
vi.mock('@/api/media/directories', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/directories')>()),
  useMediaDirectoriesApi: () => net,
}))

const dirActions = { preview: vi.fn(), confirm: vi.fn() }
vi.mock('@/api/media/directoryActions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/directoryActions')>()),
  useDirectoryActions: () => dirActions,
}))
const prompt = vi.fn()
vi.mock('@/composables/usePrompt', () => ({ usePrompt: () => ({ prompt }) }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: CloudDirPicker } = await import('@/features/media/components/CloudDirPicker.vue')
const { DirectoryActionError } = await import('@/api/media/directoryActions')
const { WriteOutcomeUnknownError, createIntent } = await import('@/api/media/request')
const { makeJob } = await import('../../../fixtures/media/jobs')

const main = makeCloudAccount()
const quark = makeCloudAccount({
  binding_id: 'binding_quark',
  provider_id: 'quark',
  name: '夸克',
  is_default: false,
  default_root_id: '888',
})
const page = (items: ReturnType<typeof makeDirEntry>[], next: string | null = null) => ({
  items,
  next_cursor: next,
  total: null,
})

describe('CloudDirPicker：账号 + 面包屑 + 子目录分页', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    net.directories.mockResolvedValue(page([]))
  })

  it('显示选中的账号和目录；目录是账号默认目录时写明', () => {
    const w = mount(CloudDirPicker, {
      props: {
        accounts: [main, quark],
        modelValue: { binding_id: 'binding_115', root_id: '2345' },
      },
    })
    expect(w.find<HTMLSelectElement>('select').element.value).toBe('binding_115')
    expect(w.find('[data-test="dir-label"]').text()).toBe('账号默认目录（ID 2345）')
  })

  it('只改一个账号的默认目录时可以不显示账号下拉（这一行前面已经写了是哪个账号）', async () => {
    const w = mount(CloudDirPicker, {
      props: {
        accounts: [quark],
        modelValue: { binding_id: 'binding_quark', root_id: '888' },
        hideAccount: true,
      },
    })
    expect(w.find('select').exists()).toBe(false)
    // 改的就是账号默认目录，不再写「账号默认目录」
    expect(w.find('[data-test="dir-label"]').text()).toBe('目录 ID 888')
    expect(w.find('[data-test="toggle-browser"]').exists()).toBe(true)
  })

  it('换账号时目录换成那个账号的默认目录', async () => {
    const w = mount(CloudDirPicker, {
      props: {
        accounts: [main, quark],
        modelValue: { binding_id: 'binding_115', root_id: '2345' },
      },
    })
    await w.find('select').setValue('binding_quark')
    expect(w.emitted('update:modelValue')).toEqual([
      [{ binding_id: 'binding_quark', root_id: '888' }],
    ])
  })

  it('打开后从根目录列子目录；点进子目录、按面包屑回上层；选这里发出当前目录', async () => {
    net.directories
      .mockResolvedValueOnce(page([makeDirEntry({ file_id: 'd_tv', name: '剧集' })]))
      .mockResolvedValueOnce(
        page([makeDirEntry({ file_id: 'd_us', name: '美剧', parent_id: 'd_tv' })]),
      )
      .mockResolvedValueOnce(page([makeDirEntry({ file_id: 'd_tv', name: '剧集' })]))
      .mockResolvedValueOnce(
        page([makeDirEntry({ file_id: 'd_us', name: '美剧', parent_id: 'd_tv' })]),
      )
    const w = mount(CloudDirPicker, {
      props: { accounts: [main], modelValue: { binding_id: 'binding_115', root_id: '2345' } },
    })
    await w.find('[data-test="toggle-browser"]').trigger('click')
    await flushPromises()
    expect(net.directories).toHaveBeenLastCalledWith(
      { binding_id: 'binding_115', parent_id: '0', cursor: null, limit: 100 },
      expect.any(AbortSignal),
    )
    await w.find('[data-folder="d_tv"]').trigger('click')
    await flushPromises()
    expect(w.findAll('[data-crumb]').map((c) => c.text())).toEqual(['根目录', '剧集'])
    await w.findAll('[data-crumb]')[0].trigger('click')
    await flushPromises()
    expect(w.findAll('[data-crumb]').map((c) => c.text())).toEqual(['根目录'])
    await w.find('[data-folder="d_tv"]').trigger('click')
    await flushPromises()
    await w.find('[data-folder="d_us"]').trigger('click')
    await flushPromises()
    await w.find('[data-test="pick-here"]').trigger('click')
    expect(w.emitted('update:modelValue')).toEqual([
      [{ binding_id: 'binding_115', root_id: 'd_us' }],
    ])
    await w.setProps({ modelValue: { binding_id: 'binding_115', root_id: 'd_us' } })
    expect(w.find('[data-test="dir-label"]').text()).toBe('剧集 / 美剧')
  })

  it('有下一页时加载更多接着往下列', async () => {
    net.directories
      .mockResolvedValueOnce(page([makeDirEntry({ file_id: 'a', name: 'A' })], 'c2'))
      .mockResolvedValueOnce(page([makeDirEntry({ file_id: 'b', name: 'B' })]))
    const w = mount(CloudDirPicker, {
      props: { accounts: [main], modelValue: { binding_id: 'binding_115', root_id: '0' } },
    })
    await w.find('[data-test="toggle-browser"]').trigger('click')
    await flushPromises()
    await w.find('[data-test="more-folders"]').trigger('click')
    await flushPromises()
    expect(net.directories).toHaveBeenLastCalledWith(
      { binding_id: 'binding_115', parent_id: '0', cursor: 'c2', limit: 100 },
      expect.any(AbortSignal),
    )
    expect(w.findAll('[data-folder]').map((f) => f.text())).toEqual(['A', 'B'])
    expect(w.find('[data-test="more-folders"]').exists()).toBe(false)
  })

  it('读目录失败时提示原因，可以重试，停在原来的位置', async () => {
    net.directories.mockRejectedValueOnce(new ApiError('读不到', 409, 'CREDENTIAL_UNAVAILABLE'))
    const w = mount(CloudDirPicker, {
      props: { accounts: [main], modelValue: { binding_id: 'binding_115', root_id: '0' } },
    })
    await w.find('[data-test="toggle-browser"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('凭据不可用')
    net.directories.mockResolvedValueOnce(page([makeDirEntry()]))
    await w.find('[data-test="retry"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').exists()).toBe(false)
    expect(w.findAll('[data-folder]')).toHaveLength(1)
  })

  it('没有可用账号时说明要先去配置里绑定', () => {
    const w = mount(CloudDirPicker, { props: { accounts: [], modelValue: null } })
    expect(w.text()).toContain('还没有可用的网盘账号')
    expect(w.find('[data-test="toggle-browser"]').exists()).toBe(false)
  })
})

describe('CloudDirPicker：新建、改名、删除目录（先检查再确认）', () => {
  const tv = makeDirEntry({ file_id: 'd_tv', name: '剧集' })
  const plan = (operation: string, actions: unknown[] = [{ before: null, after: {} }]) => ({
    preview_job_id: 'job_p',
    revision: 2,
    operation,
    binding_id: 'binding_115',
    actions,
    source_tree: [],
    digest: 'd'.repeat(64),
    expires_at_ms: 1,
  })

  async function openBrowser(modelValue = { binding_id: 'binding_115', root_id: '2345' }) {
    const w = mount(CloudDirPicker, { props: { accounts: [main], modelValue } })
    await w.find('[data-test="toggle-browser"]').trigger('click')
    await flushPromises()
    return w
  }

  beforeEach(() => {
    vi.clearAllMocks()
    net.directories.mockResolvedValue(page([tv]))
    confirm.mockResolvedValue(true)
    dirActions.confirm.mockResolvedValue(makeJob({ state: 'succeeded' }))
  })

  it('新建文件夹：问名字，先检查再确认，确认了才建；建好重读这一层', async () => {
    prompt.mockResolvedValueOnce('  Season 1 ')
    dirActions.preview.mockResolvedValueOnce(plan('mkdir'))
    const w = await openBrowser()
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(dirActions.preview).toHaveBeenCalledWith(
      { operation: 'mkdir', binding_id: 'binding_115', target_parent_id: '0', name: 'Season 1' },
      '新建文件夹：Season 1',
      expect.any(AbortSignal),
    )
    expect(confirm.mock.calls[0][0].message).toContain('在「根目录」里新建「Season 1」')
    expect(dirActions.confirm).toHaveBeenCalledWith(
      expect.objectContaining({ preview_job_id: 'job_p' }),
      '新建文件夹：Season 1',
      expect.any(AbortSignal),
    )
    expect(net.directories).toHaveBeenCalledTimes(2)
    expect(toast.success).toHaveBeenCalledWith('已新建文件夹「Season 1」')

    // 不填、取消确认都不往下走
    prompt.mockResolvedValueOnce(null)
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(dirActions.preview).toHaveBeenCalledTimes(1)
    prompt.mockResolvedValueOnce('Season 2')
    dirActions.preview.mockResolvedValueOnce(plan('mkdir'))
    confirm.mockResolvedValueOnce(false)
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(dirActions.confirm).toHaveBeenCalledTimes(1)

    // 进了子目录就建在子目录里
    await w.find('[data-folder="d_tv"]').trigger('click')
    await flushPromises()
    prompt.mockResolvedValueOnce('Season 3')
    dirActions.preview.mockResolvedValueOnce(plan('mkdir'))
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(dirActions.preview.mock.calls.at(-1)?.[0]).toMatchObject({ target_parent_id: 'd_tv' })
    expect(confirm.mock.calls.at(-1)?.[0].message).toContain('在「剧集」里新建「Season 3」')
  })

  it('名字不合法时就地说明，不发请求', async () => {
    prompt.mockResolvedValueOnce('a/b')
    const w = await openBrowser()
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('名称里不能有')
    expect(dirActions.preview).not.toHaveBeenCalled()
    prompt.mockResolvedValueOnce('结尾是点.')
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('不能以空格或点结尾')
  })

  it('改名：默认填原名，没改不发；改了先检查再确认', async () => {
    prompt.mockResolvedValueOnce('剧集')
    const w = await openBrowser()
    await w.find('[data-rename="d_tv"]').trigger('click')
    await flushPromises()
    expect(prompt.mock.calls[0][0].defaultValue).toBe('剧集')
    expect(dirActions.preview).not.toHaveBeenCalled()
    prompt.mockResolvedValueOnce('电视剧')
    dirActions.preview.mockResolvedValueOnce(plan('rename'))
    await w.find('[data-rename="d_tv"]').trigger('click')
    await flushPromises()
    expect(dirActions.preview).toHaveBeenCalledWith(
      { operation: 'rename', binding_id: 'binding_115', file_ids: ['d_tv'], name: '电视剧' },
      '目录改名：剧集 → 电视剧',
      expect.any(AbortSignal),
    )
    expect(confirm.mock.calls[0][0].message).toContain('「剧集」改名为「电视剧」')
    expect(toast.success).toHaveBeenCalledWith('已改名为「电视剧」')
  })

  it('删除：先列出要删的再确认（标成危险），写明连里面的一起删；选中的目录和它的上层不让删', async () => {
    const entry = (id: string, isDir: boolean) => ({
      before: {
        binding_id: 'binding_115',
        file_id: id,
        parent_id: 'd_tv',
        name: id,
        is_dir: isDir,
      },
      after: null,
    })
    dirActions.preview.mockResolvedValueOnce(
      plan('delete', [entry('e1.mkv', false), entry('季', true), entry('d_tv', true)]),
    )
    const w = await openBrowser()
    await w.find('[data-delete="d_tv"]').trigger('click')
    await flushPromises()
    expect(dirActions.preview).toHaveBeenCalledWith(
      { operation: 'delete', binding_id: 'binding_115', file_ids: ['d_tv'], recursive: true },
      '删除目录：剧集',
      expect.any(AbortSignal),
    )
    const asked = confirm.mock.calls[0][0]
    expect(asked.danger).toBe(true)
    expect(asked.message).toContain('连同里面的 1 个文件、1 个文件夹')
    expect(asked.message).toContain('不能撤销')
    expect(dirActions.confirm).toHaveBeenCalled()
    w.unmount()

    const v = await openBrowser({ binding_id: 'binding_115', root_id: 'd_tv' })
    await v.find('[data-delete="d_tv"]').trigger('click')
    await flushPromises()
    expect(v.find('[role="alert"]').text()).toContain('现在选中的目录')
    expect(dirActions.preview).toHaveBeenCalledTimes(1)
  })

  it('检查或执行没成功写原因（例如同名）；没收到结果时提示核对并重读', async () => {
    prompt.mockResolvedValue('剧集')
    dirActions.preview.mockRejectedValueOnce(
      new DirectoryActionError(
        makeJob({
          state: 'failed',
          error: { code: 'PATH_CONFLICT', message: '目标目录已存在同名条目' },
        }),
      ),
    )
    const w = await openBrowser()
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('目标目录已存在同名条目')

    const intent = createIntent({ method: 'POST', path: '/x', description: '新建文件夹：剧集' })
    intent.state = 'unknown'
    dirActions.preview.mockResolvedValueOnce(plan('mkdir'))
    dirActions.confirm.mockRejectedValueOnce(
      new WriteOutcomeUnknownError(intent, new Error('断网')),
    )
    prompt.mockResolvedValueOnce('剧集 2')
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('没收到结果')
    expect(net.directories).toHaveBeenCalledTimes(2)
  })

  it('正在检查、执行时写明，其他按钮点不了', async () => {
    let finish: (value: unknown) => void = () => {}
    prompt.mockResolvedValueOnce('新的')
    dirActions.preview.mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
    const w = await openBrowser()
    await w.find('[data-test="mkdir"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="dir-busy"]').text()).toContain('正在检查')
    expect(w.find('[data-test="pick-here"]').attributes('disabled')).toBeDefined()
    expect(w.find('[data-rename="d_tv"]').attributes('disabled')).toBeDefined()
    finish(plan('mkdir'))
    await flushPromises()
    expect(w.find('[data-test="dir-busy"]').exists()).toBe(false)
  })
})
