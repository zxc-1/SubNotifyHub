import { mount } from '@vue/test-utils'
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useAppStore } from '@/stores/app'

// 页面接线契约：按 skin 渲染正确外壳/背景；子组件用替身，聚焦分支逻辑。

vi.mock('@/features/auth/components/WarpIntro.vue', () => ({
  default: { name: 'WarpIntro', template: '<div class="warp-stub"><slot /></div>' },
}))
vi.mock('@/features/auth/SparkAuthShell.vue', () => ({
  default: {
    name: 'SparkAuthShell',
    props: ['variant', 'tag'],
    template: '<div class="spark-shell-stub" :data-variant="variant"><slot /></div>',
  },
}))
vi.mock('@/features/auth/spark/SparkField.vue', () => ({
  default: {
    name: 'SparkField',
    props: ['mode'],
    template: '<canvas class="spark-bg-stub" :data-mode="mode" />',
  },
}))
vi.mock('@/components/GlobalBackground.vue', () => ({
  default: { name: 'GlobalBackground', template: '<div class="global-bg-stub" />' },
}))

const replace = vi.fn()
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {}, meta: {} }),
  useRouter: () => ({ replace, push: vi.fn() }),
  RouterLink: { name: 'RouterLink', template: '<a><slot /></a>' },
}))
vi.mock('@/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }),
}))

function stubGlobals(): void {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((q: string) => ({
      matches: false,
      media: q,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
      onchange: null,
    })),
  )
}

describe('skin wiring · LoginPage', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    stubGlobals()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('classic skin renders WarpIntro, not SparkAuthShell', async () => {
    const LoginPage = (await import('@/features/auth/LoginPage.vue')).default
    const wrapper = mount(LoginPage, { attachTo: document.body })
    expect(wrapper.find('.warp-stub').exists()).toBe(true)
    expect(wrapper.find('.spark-shell-stub').exists()).toBe(false)
    wrapper.unmount()
  })

  it('spark skin renders SparkAuthShell(variant=login), not WarpIntro', async () => {
    const store = useAppStore()
    store.setSkin('spark')
    const LoginPage = (await import('@/features/auth/LoginPage.vue')).default
    const wrapper = mount(LoginPage, { attachTo: document.body })
    const shell = wrapper.find('.spark-shell-stub')
    expect(shell.exists()).toBe(true)
    expect(shell.attributes('data-variant')).toBe('login')
    expect(wrapper.find('.warp-stub').exists()).toBe(false)
    wrapper.unmount()
  })

  it('does not render a floating skin fab on the page (toggle lives in the shell bar)', async () => {
    const LoginPage = (await import('@/features/auth/LoginPage.vue')).default
    const wrapper = mount(LoginPage, { attachTo: document.body })
    // ⑦ 切换入口已下沉到外壳 bar,页面层不再渲染浮动 fab(避免浮层压住 bar 内元素)
    expect(wrapper.find('.skin-fab').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('skin wiring · PasswordPage', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    stubGlobals()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('spark skin renders SparkAuthShell(variant=password)', async () => {
    const store = useAppStore()
    store.setSkin('spark')
    const PasswordPage = (await import('@/features/auth/PasswordPage.vue')).default
    const wrapper = mount(PasswordPage, { attachTo: document.body })
    const shell = wrapper.find('.spark-shell-stub')
    expect(shell.exists()).toBe(true)
    expect(shell.attributes('data-variant')).toBe('password')
    wrapper.unmount()
  })

  it('does not render a floating skin fab on the page (toggle lives in the shell bar)', async () => {
    const PasswordPage = (await import('@/features/auth/PasswordPage.vue')).default
    const wrapper = mount(PasswordPage, { attachTo: document.body })
    expect(wrapper.find('.skin-fab').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('skin wiring · App background', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    stubGlobals()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('classic skin renders GlobalBackground in non-blank layout', async () => {
    const App = (await import('@/App.vue')).default
    const wrapper = mount(App, {
      global: {
        stubs: {
          TopBar: true,
          CmdPalette: true,
          ConfirmDialog: true,
          ToastStack: true,
          ImportDock: true,
          RouterView: true,
        },
        mocks: { $route: { meta: {} } },
      },
      attachTo: document.body,
    })
    expect(wrapper.find('.global-bg-stub').exists()).toBe(true)
    expect(wrapper.find('.spark-bg-stub').exists()).toBe(false)
    wrapper.unmount()
  })

  it('spark skin renders SparkField(mode=background) in non-blank layout', async () => {
    const store = useAppStore()
    store.setSkin('spark')
    const App = (await import('@/App.vue')).default
    const wrapper = mount(App, {
      global: {
        stubs: {
          TopBar: true,
          CmdPalette: true,
          ConfirmDialog: true,
          ToastStack: true,
          ImportDock: true,
          RouterView: true,
        },
        mocks: { $route: { meta: {} } },
      },
      attachTo: document.body,
    })
    const bg = wrapper.find('.spark-bg-stub')
    expect(bg.exists()).toBe(true)
    expect(bg.attributes('data-mode')).toBe('background')
    expect(wrapper.find('.global-bg-stub').exists()).toBe(false)
    wrapper.unmount()
  })
})
