// 新建转存抽屉：粘贴分享链接 → 读取 → 选文件或整目录 → 转存到 115 Cookie 目标。
// 链接一粘贴就显示认出的网盘（只做展示，真正识别以后端为准）；粘底条写已选几个文件、共多大。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const http = vi.hoisted(() => ({ list: vi.fn(), selection: vi.fn() }))
const targets = vi.hoisted(() => ({ cloud115Folders: vi.fn() }))
vi.mock('@/features/rapid/api', () => ({ useRapidApi: () => ({ shares: http, targets }) }))
vi.mock('@/components/Drawer.vue', () => ({
  default: {
    props: ['open'],
    emits: ['close'],
    template: '<div v-if="open"><slot name="hero" title-id="t" /><slot /><slot name="footer" /></div>',
  },
}))

const { default: RapidNewTransferDrawer } = await import('@/features/rapid/components/RapidNewTransferDrawer.vue')

const GB = 1024 ** 3
const entries = [
  { name: 'Movie.mkv', size: 1024, is_dir: false, ref: 'file-ref' },
  { name: 'Series', size: 0, is_dir: true, ref: 'dir-ref' },
]
async function mountBrowser() {
  const wrapper = mount(RapidNewTransferDrawer, { props: { open: true } })
  await wrapper.get('[name="raw_url"]').setValue('https://share.test/id')
  await wrapper.get('[name="password"]').setValue('code')
  await wrapper.get('[data-test="list-share"]').trigger('submit')
  await flushPromises()
  return wrapper
}
beforeEach(() => {
  vi.resetAllMocks()
  http.list.mockResolvedValue({ entries, total: 2 })
  http.selection.mockResolvedValue([
    { task_id: 't-1', kind: 'task', status: 'pending', accepted_at: '' },
  ])
  targets.cloud115Folders.mockImplementation(async (cid: string) => ({
    folders: cid === '0' ? [{ cid: '11', name: '电影' }] : [],
    total: null,
    next_offset: null,
  }))
})
describe('RapidNewTransferDrawer', () => {
  it('浏览分享并将所选文件提交至 115 Cookie 目标', async () => {
    const wrapper = await mountBrowser()
    expect(http.list).toHaveBeenCalledWith(
      { raw_url: 'https://share.test/id', password: 'code', cid: '0' },
      expect.any(AbortSignal),
    )
    await wrapper.get('[data-ref="file-ref"] input[type="checkbox"]').setValue(true)
    await wrapper.get('[data-test="submit-files"]').trigger('click')
    await flushPromises()
    expect(http.selection).toHaveBeenCalledWith({
      raw_url: 'https://share.test/id',
      password: 'code',
      refs: ['file-ref'],
      target_cid: '0',
      target_type: '115_normal',
    })
    expect(wrapper.emitted('submitted')).toHaveLength(1)
    expect(wrapper.text()).toContain('已提交 1 个文件')
    expect(wrapper.find('select').exists()).toBe(false)
  })

  it('进入和返回目录，整目录沿原生入口建立 batch', async () => {
    const wrapper = await mountBrowser()
    await wrapper.get('[data-ref="dir-ref"] [data-test="enter-directory"]').trigger('click')
    await flushPromises()
    expect(http.list).toHaveBeenLastCalledWith(
      { raw_url: 'https://share.test/id', password: 'code', cid: 'dir-ref' },
      expect.any(AbortSignal),
    )
    await wrapper.get('[data-test="parent-directory"]').trigger('click')
    await flushPromises()
    expect(http.list).toHaveBeenLastCalledWith(
      { raw_url: 'https://share.test/id', password: 'code', cid: '0' },
      expect.any(AbortSignal),
    )
    http.selection.mockResolvedValue({ batch_id: 'b-1', kind: 'batch', status: 'pending' })
    await wrapper.get('[data-ref="dir-ref"] [data-test="submit-directory"]').trigger('click')
    await flushPromises()
    expect(http.selection).toHaveBeenLastCalledWith({
      raw_url: 'https://share.test/id',
      password: 'code',
      refs: ['dir-ref'],
      target_cid: '0',
      target_type: '115_normal',
      directory: true,
    })
    expect(wrapper.text()).toContain('目录任务已提交')
  })

  it('在保存位置里选 115 目录后，提交用所选目录 ID', async () => {
    const wrapper = await mountBrowser()
    expect(wrapper.get('[data-test="target-path"]').text()).toBe('115 根目录')
    await wrapper.get('[data-test="toggle-target"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-test="target-folder"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-test="pick-target"]').trigger('click')
    expect(wrapper.get('[data-test="target-path"]').text()).toBe('电影')
    await wrapper.get('[data-ref="file-ref"] input[type="checkbox"]').setValue(true)
    await wrapper.get('[data-test="submit-files"]').trigger('click')
    await flushPromises()
    expect(http.selection).toHaveBeenCalledWith(expect.objectContaining({ refs: ['file-ref'], target_cid: '11', target_type: '115_normal' }))
  })

  it('拒绝无效目标目录，不将网络错误细节或提取码显示在错误消息', async () => {
    const wrapper = await mountBrowser()
    await wrapper.get('[data-ref="file-ref"] input[type="checkbox"]').setValue(true)
    await wrapper.get('[data-test="toggle-target"]').trigger('click')
    await flushPromises()
    await wrapper.get('[name="target_cid"]').setValue('invalid')
    await wrapper.get('[data-test="submit-files"]').trigger('click')
    expect(http.selection).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('目标目录 ID 必须是数字')
    await wrapper.get('[name="target_cid"]').setValue('0')
    http.selection.mockRejectedValue(new Error('cookie=secret code'))
    await wrapper.get('[data-test="submit-files"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('提交失败')
    expect(wrapper.text()).not.toContain('secret')
  })

  it('粘贴链接即显示认出的网盘；认不出不显示', async () => {
    const wrapper = mount(RapidNewTransferDrawer, { props: { open: true } })
    expect(wrapper.find('.nt-source').exists()).toBe(false)
    await wrapper.get('[name="raw_url"]').setValue('https://pan.quark.cn/s/5c1f0a7e9b2d')
    expect(wrapper.get('.nt-source').text()).toBe('夸克')
    await wrapper.get('[name="raw_url"]').setValue('https://share.test/id')
    expect(wrapper.find('.nt-source').exists()).toBe(false)
  })

  it('目录行没有勾选框，只有「进入」和「整目录转存」；粘底条写已选几个文件、共多大', async () => {
    http.list.mockResolvedValue({
      entries: [
        { name: 'Extras', size: 0, is_dir: true, ref: 'd1' },
        { name: 'Dune.Part.Two.2160p.mkv', size: 68.7 * GB, is_dir: false, ref: 'f1' },
        { name: 'Dune.Part.Two.1080p.mkv', size: 9.8 * GB, is_dir: false, ref: 'f2' },
      ],
      total: 3,
    })
    const wrapper = await mountBrowser()
    expect(wrapper.find('[data-ref="d1"] input[type="checkbox"]').exists()).toBe(false)
    expect(wrapper.get('[data-ref="d1"] [data-test="enter-directory"]').attributes('aria-label')).toBe('打开目录 Extras')
    expect(wrapper.get('[data-ref="d1"] [data-test="submit-directory"]').text()).toBe('整目录转存')
    expect(wrapper.get('.nt-crumb').text()).toContain('分享根目录')
    expect(wrapper.get('.nt-crumb').text()).toContain('3 项')

    const sum = () => wrapper.get('.nt-sum').text()
    expect(sum()).toContain('勾选要转存的文件')
    expect(wrapper.get('[data-test="submit-files"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-ref="f1"] input[type="checkbox"]').setValue(true)
    await wrapper.get('[data-ref="f2"] input[type="checkbox"]').setValue(true)
    expect(sum()).toBe('已选 2 个文件 · 78.5 GB')
    expect(wrapper.get('[data-ref="f1"]').classes()).toContain('is-on')
    expect(wrapper.get('[data-ref="d1"]').classes()).not.toContain('is-on')
    expect(wrapper.get('[data-test="submit-files"]').attributes('disabled')).toBeUndefined()
  })
})
