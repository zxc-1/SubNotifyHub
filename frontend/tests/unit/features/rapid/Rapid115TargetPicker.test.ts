// 保存位置选择器：浏览 115 目录挑一个保存位置；目录读不出来时可以直接填目录 ID。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { ApiError } from '@/api/errors'

const targets = vi.hoisted(() => ({ cloud115Folders: vi.fn() }))
vi.mock('@/features/rapid/api', () => ({ useRapidApi: () => ({ targets }) }))

const { default: Rapid115TargetPicker } = await import('@/features/rapid/components/Rapid115TargetPicker.vue')

function page(folders: Array<{ cid: string; name: string }>, next_offset: number | null = null) {
  return { folders, total: null, next_offset }
}

async function mountOpen(modelValue = '0') {
  const wrapper = mount(Rapid115TargetPicker, { props: { modelValue } })
  await wrapper.get('[data-test="toggle-target"]').trigger('click')
  await flushPromises()
  return wrapper
}

const folderNames = (wrapper: ReturnType<typeof mount>) => wrapper.findAll('[data-test="target-folder"]').map((b) => b.text())

beforeEach(() => {
  vi.resetAllMocks()
  targets.cloud115Folders.mockImplementation(async (cid: string) =>
    cid === '0' ? page([{ cid: '11', name: '电影' }, { cid: '12', name: '剧集' }]) : page([{ cid: '21', name: '2024' }]),
  )
})

describe('Rapid115TargetPicker', () => {
  it('默认存到 115 根目录；打开后列出根目录下的文件夹', async () => {
    const wrapper = mount(Rapid115TargetPicker, { props: { modelValue: '0' } })
    expect(wrapper.get('[data-test="target-path"]').text()).toBe('115 根目录')
    expect(targets.cloud115Folders).not.toHaveBeenCalled()
    await wrapper.get('[data-test="toggle-target"]').trigger('click')
    await flushPromises()
    expect(targets.cloud115Folders).toHaveBeenCalledWith('0', expect.objectContaining({ offset: 0 }))
    expect(folderNames(wrapper)).toEqual(['电影', '剧集'])
  })

  it('进入子目录再选「存到这里」：回传所选目录 ID，收起后显示路径', async () => {
    const wrapper = await mountOpen()
    await wrapper.findAll('[data-test="target-folder"]')[0].trigger('click')
    await flushPromises()
    expect(targets.cloud115Folders).toHaveBeenLastCalledWith('11', expect.objectContaining({ offset: 0 }))
    await wrapper.findAll('[data-test="target-folder"]')[0].trigger('click')
    await flushPromises()
    expect(wrapper.get('.tp-crumbs').text()).toContain('电影')
    await wrapper.get('[data-test="pick-target"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['21'])
    expect(wrapper.find('[data-test="target-folder"]').exists()).toBe(false)
    expect(wrapper.get('[data-test="target-path"]').text()).toBe('电影 / 2024')
  })

  it('点面包屑回到上层目录', async () => {
    const wrapper = await mountOpen()
    await wrapper.findAll('[data-test="target-folder"]')[0].trigger('click')
    await flushPromises()
    await wrapper.findAll('.tp-crumb')[0].trigger('click')
    await flushPromises()
    expect(targets.cloud115Folders).toHaveBeenLastCalledWith('0', expect.objectContaining({ offset: 0 }))
    expect(folderNames(wrapper)).toEqual(['电影', '剧集'])
  })

  it('进入子目录失败时保留原来的列表和位置，并说明原因', async () => {
    const wrapper = await mountOpen()
    targets.cloud115Folders.mockRejectedValueOnce(new ApiError('服务器开小差', 503, 'dedup.sources.cloud115_temporary'))
    await wrapper.findAll('[data-test="target-folder"]')[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('115 暂时不响应，请稍后重试')
    expect(folderNames(wrapper)).toEqual(['电影', '剧集'])
    await wrapper.get('[data-test="pick-target"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['0'])
  })

  it('没配置 115 Cookie 时说清楚，并可以直接填目录 ID', async () => {
    targets.cloud115Folders.mockRejectedValue(new ApiError('未配置 CLOUD115_COOKIE', 400, 'dedup.sources.cloud115_not_configured'))
    const wrapper = await mountOpen()
    expect(wrapper.text()).toContain('还没配置 115 Cookie')
    await wrapper.get('[name="target_cid"]').setValue('2894')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['2894'])
    expect(wrapper.get('[data-test="target-path"]').text()).toBe('目录 ID 2894')
  })

  it('文件夹多于一页时可以加载更多；空目录提示可以直接存到这里', async () => {
    targets.cloud115Folders.mockResolvedValueOnce(page([{ cid: '11', name: '电影' }], 200)).mockResolvedValueOnce(page([{ cid: '13', name: '纪录片' }]))
    const wrapper = await mountOpen()
    await wrapper.get('[data-test="more-folders"]').trigger('click')
    await flushPromises()
    expect(targets.cloud115Folders).toHaveBeenLastCalledWith('0', expect.objectContaining({ offset: 200 }))
    expect(folderNames(wrapper)).toEqual(['电影', '纪录片'])
    expect(wrapper.find('[data-test="more-folders"]').exists()).toBe(false)

    targets.cloud115Folders.mockResolvedValueOnce(page([]))
    await wrapper.findAll('[data-test="target-folder"]')[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('这里没有子文件夹，可以直接存到这里')
  })
})
