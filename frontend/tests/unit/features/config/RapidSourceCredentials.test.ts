import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import RapidSourceCredentials from '@/features/config/components/RapidSourceCredentials.vue'

const configure = vi.hoisted(() => vi.fn())
vi.mock('@/features/rapid/api', () => ({ useRapidApi: () => ({ sources: { configure } }) }))
const provider = {
  provider: 'pikpak_share',
  provider_id: 'pikpak',
  label: 'PikPak',
  configured: true,
  fields: [
    'access_token',
    'refresh_token',
    'client_id',
    'client_secret',
    'device_id',
    'captcha_sign',
  ],
}

async function mountForm() {
  return mount(RapidSourceCredentials, { props: { providers: [provider] } })
}

beforeEach(() => {
  configure.mockReset()
  configure.mockResolvedValue({ provider_id: 'pikpak', configured: true, revision: 2 })
})
describe('RapidSourceCredentials', () => {
  it('字段有用户标签、敏感输入隐藏，保存仅提交本次填写并清空输入', async () => {
    const wrapper = await mountForm()
    expect(wrapper.get('[name="access_token"]').attributes('type')).toBe('password')
    expect(wrapper.get('[name="client_secret"]').attributes('type')).toBe('password')
    expect(wrapper.get('[name="captcha_sign"]').attributes('type')).toBe('password')
    expect(wrapper.get('[name="client_id"]').attributes('type')).toBe('text')
    expect(wrapper.text()).toContain('访问令牌')
    expect(wrapper.text()).toContain('留空保留已保存值')
    await wrapper.get('[name="access_token"]').setValue('new-token')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(configure).toHaveBeenCalledWith('pikpak', { access_token: 'new-token' })
    expect((wrapper.get('[name="access_token"]').element as HTMLInputElement).value).toBe('')
    expect(wrapper.text()).toContain('来源配置已保存')
    expect(wrapper.text()).not.toContain('new-token')
    expect(wrapper.emitted('saved')).toHaveLength(1)
  })

  it('空表单不写入，失败只显示通用提示不回显后端敏感错误', async () => {
    const wrapper = await mountForm()
    await wrapper.get('form').trigger('submit')
    expect(configure).not.toHaveBeenCalled()
    configure.mockRejectedValue(new Error('token=secret upstream'))
    await wrapper.get('[name="access_token"]').setValue('new-token')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('保存失败')
    expect(wrapper.text()).not.toContain('secret')
    wrapper.unmount()
  })
})
