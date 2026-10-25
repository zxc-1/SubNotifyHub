import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import RapidShareSelection from '@/features/rapid/components/RapidShareSelection.vue'

const http = vi.hoisted(() => ({ list: vi.fn(), selection: vi.fn() }))
vi.mock('@/features/rapid/api', () => ({ useRapidApi: () => ({ shares: http }) }))
const entries = [
  { name: 'Movie.mkv', size: 1024, is_dir: false, ref: 'file-ref' },
  { name: 'Series', size: 0, is_dir: true, ref: 'dir-ref' },
]
async function mountBrowser() {
  const wrapper = mount(RapidShareSelection)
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
})
describe('RapidShareSelection', () => {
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

  it('拒绝无效目标目录，不将网络错误细节或提取码显示在错误消息', async () => {
    const wrapper = await mountBrowser()
    await wrapper.get('[data-ref="file-ref"] input[type="checkbox"]').setValue(true)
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
})
