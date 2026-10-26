import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import RapidSourceDrawer from '@/features/config/components/RapidSourceDrawer.vue'
import type { RapidProviderCapability } from '@/features/rapid/types'

const configure = vi.hoisted(() => vi.fn())
const toastSuccess = vi.hoisted(() => vi.fn())
vi.mock('@/features/rapid/api', () => ({ useRapidApi: () => ({ sources: { configure } }) }))
vi.mock('@/composables/useToast', () => ({
  useToast: () => ({ success: toastSuccess, error: vi.fn(), info: vi.fn(), warn: vi.fn() }),
}))
const confirmFn = vi.hoisted(() => vi.fn())
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: confirmFn }) }))

const pikpak: RapidProviderCapability = {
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
const quark: RapidProviderCapability = {
  provider: 'quark_share',
  provider_id: 'quark',
  label: '夸克',
  configured: false,
  fields: ['cookie', 'temp_dir_id'],
}
const ali: RapidProviderCapability = {
  provider: 'aliyun_share',
  provider_id: 'aliyun',
  label: '阿里云盘',
  configured: false,
  fields: ['refresh_token', 'access_token', 'user_id', 'drive_id', 'temp_dir_id'],
  login_methods: [{ method: 'qr', label: '阿里云盘 App 扫码' }],
}
const QrStub = {
  name: 'RapidSourceQrLogin',
  props: ['providerId', 'name', 'label'],
  emits: ['authorized'],
  template: '<div data-test="qr" :data-provider="providerId" :data-label="label" />',
}

const mounted: VueWrapper[] = []
function mountDrawer(props: Record<string, unknown> = {}) {
  const wrapper = mount(RapidSourceDrawer, {
    props: { open: true, provider: pikpak, ...props },
    global: { stubs: { teleport: true } },
  })
  mounted.push(wrapper)
  return wrapper
}

beforeEach(() => {
  configure.mockReset()
  toastSuccess.mockReset()
  confirmFn.mockReset()
  configure.mockResolvedValue({ provider_id: 'pikpak', configured: true, revision: 2 })
})
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

describe('RapidSourceDrawer', () => {
  it('标题为来源名，基础字段直接展示、高级字段收进折叠区，密钥类输入默认隐藏', () => {
    const wrapper = mountDrawer()
    expect(wrapper.get('.drawer-title').text()).toBe('PikPak')
    expect(wrapper.get('form').attributes('aria-label')).toBe('PikPak来源凭据')
    expect(wrapper.find('.rapid-drawer-basic [name="access_token"]').exists()).toBe(true)
    expect(wrapper.find('.rapid-drawer-advanced [name="client_id"]').exists()).toBe(true)
    expect(wrapper.get('.rapid-drawer-advanced').element.hasAttribute('open')).toBe(false)
    expect(wrapper.get('[name="access_token"]').attributes('type')).toBe('password')
    expect(wrapper.get('[name="client_secret"]').attributes('type')).toBe('password')
    expect(wrapper.get('[name="captcha_sign"]').attributes('type')).toBe('password')
    expect(wrapper.get('[name="client_id"]').attributes('type')).toBe('text')
    expect(wrapper.text()).toContain('访问令牌')
    expect(wrapper.text()).toContain('留空保留已保存值')
    expect(wrapper.text()).toContain('设备')
  })

  it('显隐按钮切换单个密钥字段的可见性', async () => {
    const wrapper = mountDrawer()
    const toggle = wrapper.get('[data-action="reveal-access_token"]')
    expect(toggle.attributes('aria-pressed')).toBe('false')
    await toggle.trigger('click')
    expect(wrapper.get('[name="access_token"]').attributes('type')).toBe('text')
    expect(toggle.attributes('aria-pressed')).toBe('true')
  })

  it('空表单不可保存；保存只提交本次填写，成功后清空、提示并关闭，不回显明文', async () => {
    const wrapper = mountDrawer()
    const save = wrapper.get('button[type="submit"]')
    expect(save.attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(configure).not.toHaveBeenCalled()

    await wrapper.get('[name="access_token"]').setValue('new-token')
    expect(save.attributes('disabled')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(configure).toHaveBeenCalledWith('pikpak', { access_token: 'new-token' })
    expect((wrapper.get('[name="access_token"]').element as HTMLInputElement).value).toBe('')
    expect(toastSuccess).toHaveBeenCalledWith('PikPak · 凭据已保存')
    expect(wrapper.emitted('saved')).toEqual([['pikpak']])
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(wrapper.html()).not.toContain('new-token')
  })

  it('失败只显示通用提示，不回显后端敏感错误，并保留输入以便重试', async () => {
    configure.mockRejectedValue(new Error('token=secret upstream'))
    const wrapper = mountDrawer()
    await wrapper.get('[name="access_token"]').setValue('new-token')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain('保存失败')
    expect(wrapper.text()).not.toContain('secret upstream')
    expect((wrapper.get('[name="access_token"]').element as HTMLInputElement).value).toBe(
      'new-token',
    )
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(wrapper.emitted('close')).toBeUndefined()
  })

  it('保存中锁定：按钮显示保存中，取消与关闭都不生效', async () => {
    let resolve!: (v: unknown) => void
    configure.mockReturnValue(new Promise((r) => (resolve = r)))
    const wrapper = mountDrawer()
    await wrapper.get('[name="access_token"]').setValue('new-token')
    await wrapper.get('form').trigger('submit')

    expect(wrapper.get('button[type="submit"]').text()).toContain('保存中')
    expect(wrapper.get('[data-action="cancel"]').attributes('disabled')).toBeDefined()
    await wrapper.get('button[aria-label="关闭"]').trigger('click')
    expect(wrapper.emitted('close')).toBeUndefined()

    resolve({ provider_id: 'pikpak', configured: true, revision: 3 })
    await flushPromises()
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('已配置来源可清除凭据：二次确认后对全部字段提交空值，成功后提示并关闭', async () => {
    confirmFn.mockResolvedValue(true)
    configure.mockResolvedValue({ provider_id: 'pikpak', configured: false, revision: 3 })
    const wrapper = mountDrawer()
    await wrapper.get('button[data-action="clear-credentials"]').trigger('click')
    await flushPromises()

    expect(confirmFn).toHaveBeenCalledWith(expect.objectContaining({ danger: true }))
    expect(configure).toHaveBeenCalledWith(
      'pikpak',
      Object.fromEntries(pikpak.fields.map((field) => [field, ''])),
    )
    expect(toastSuccess).toHaveBeenCalledWith('PikPak · 凭据已清除')
    expect(wrapper.emitted('saved')).toEqual([['pikpak']])
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('取消确认不清除；未配置来源不显示清除入口', async () => {
    confirmFn.mockResolvedValue(false)
    const wrapper = mountDrawer()
    await wrapper.get('button[data-action="clear-credentials"]').trigger('click')
    await flushPromises()
    expect(configure).not.toHaveBeenCalled()
    expect(wrapper.emitted('close')).toBeUndefined()

    await wrapper.setProps({ provider: quark })
    expect(wrapper.find('button[data-action="clear-credentials"]').exists()).toBe(false)
  })

  it('支持扫码的来源默认扫码登录：不显示手填表单与保存；可切到手动填写', async () => {
    const wrapper = mount(RapidSourceDrawer, {
      props: { open: true, provider: ali },
      global: { stubs: { teleport: true, RapidSourceQrLogin: QrStub } },
    })
    mounted.push(wrapper)
    const qrTab = wrapper.get('button[data-mode="qr"]')
    expect(qrTab.attributes('aria-pressed')).toBe('true')
    expect(qrTab.text()).toContain('扫码登录')
    expect(wrapper.get('[data-test="qr"]').attributes('data-label')).toBe('阿里云盘 App 扫码')
    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.find('button[type="submit"]').exists()).toBe(false)

    await wrapper.get('button[data-mode="manual"]').trigger('click')
    expect(wrapper.find('[data-test="qr"]').exists()).toBe(false)
    expect(wrapper.find('[name="refresh_token"]').exists()).toBe(true)
    expect(wrapper.find('button[type="submit"]').exists()).toBe(true)
  })

  it('扫码授权成功：提示、刷新来源状态并关闭抽屉', async () => {
    const wrapper = mount(RapidSourceDrawer, {
      props: { open: true, provider: ali },
      global: { stubs: { teleport: true, RapidSourceQrLogin: QrStub } },
    })
    mounted.push(wrapper)
    wrapper.findComponent({ name: 'RapidSourceQrLogin' }).vm.$emit('authorized')
    await flushPromises()
    expect(toastSuccess).toHaveBeenCalledWith('阿里云盘 · 登录成功，凭据已保存')
    expect(wrapper.emitted('saved')).toEqual([['aliyun']])
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('不支持扫码的来源只有手动填写，不显示方式切换', () => {
    const wrapper = mountDrawer({ provider: quark })
    expect(wrapper.find('button[data-mode="qr"]').exists()).toBe(false)
    expect(wrapper.find('form').exists()).toBe(true)
  })

  it('切换来源或重新打开时清空未保存输入', async () => {
    const wrapper = mountDrawer()
    await wrapper.get('[name="access_token"]').setValue('typed')
    await wrapper.setProps({ provider: quark })
    expect((wrapper.get('[name="cookie"]').element as HTMLInputElement).value).toBe('')
    await wrapper.get('[name="cookie"]').setValue('typed-cookie')
    await wrapper.setProps({ open: false })
    await wrapper.setProps({ open: true })
    expect((wrapper.get('[name="cookie"]').element as HTMLInputElement).value).toBe('')
  })

  it('手动填写附「如何获取」：未配置默认展开，已配置收起；可扫码的来源先提示扫码', async () => {
    const fresh = mountDrawer({ provider: quark })
    const guide = fresh.get('details.rapid-guide')
    expect(guide.attributes('open')).toBeDefined()
    expect(guide.text()).toContain('pan.quark.cn')
    expect(fresh.find('[data-test="qr-tip"]').exists()).toBe(false)

    const saved = mountDrawer({ provider: pikpak })
    expect(saved.get('details.rapid-guide').attributes('open')).toBeUndefined()

    const wrapper = mount(RapidSourceDrawer, {
      props: { open: true, provider: ali },
      global: { stubs: { teleport: true, RapidSourceQrLogin: QrStub } },
    })
    mounted.push(wrapper)
    expect(wrapper.find('details.rapid-guide').exists()).toBe(false)
    await wrapper.get('button[data-mode="manual"]').trigger('click')
    expect(wrapper.find('details.rapid-guide').exists()).toBe(true)
    expect(wrapper.get('[data-test="qr-tip"]').text()).toContain('扫码')
  })
})
