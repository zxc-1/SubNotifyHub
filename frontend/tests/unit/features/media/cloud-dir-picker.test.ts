import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ApiError } from '@/api/errors'
import { makeCloudAccount, makeDirEntry } from '../../../fixtures/media/subscriptions'

const net = { directories: vi.fn(), cloudAccounts: vi.fn() }
vi.mock('@/api/media/directories', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/directories')>()),
  useMediaDirectoriesApi: () => net,
}))

const { default: CloudDirPicker } = await import('@/features/media/components/CloudDirPicker.vue')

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
