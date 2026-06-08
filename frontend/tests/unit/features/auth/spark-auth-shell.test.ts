import { mount } from '@vue/test-utils'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

// SparkAuthShell 结构契约:火花背景 + 浅色卡片 slot + variant + ready 事件。
// 视觉正确性由浏览器人工验收;此处覆盖结构与开场→就绪流程。

// SparkField 被替身,避免真实 canvas 引擎在结构测试里运行
vi.mock('@/features/auth/spark/SparkField.vue', () => ({
  default: {
    name: 'SparkField',
    props: ['mode', 'align'],
    emits: ['filled'],
    template: '<canvas class="spark-field-stub" :data-mode="mode" :data-align="align" />',
  },
}))

// SkinToggle 替身:避免引入 pinia 依赖,聚焦"切换入口是否内嵌进 bar"
vi.mock('@/components/SkinToggle.vue', () => ({
  default: {
    name: 'SkinToggle',
    props: ['variant'],
    template: '<button class="skin-toggle-stub" :data-variant="variant" />',
  },
}))

async function importShell() {
  return (await import('@/features/auth/SparkAuthShell.vue')).default
}

describe('SparkAuthShell', () => {
  beforeEach(() => {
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
  })
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('renders the spark background and default slot content', async () => {
    const Shell = await importShell()
    const wrapper = mount(Shell, {
      props: { variant: 'login', tag: '登录' },
      slots: { default: '<form aria-label="login-form"></form>' },
      attachTo: document.body,
    })
    expect(wrapper.find('.spark-field-stub').exists()).toBe(true)
    expect(wrapper.find('form[aria-label="login-form"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('applies a spark-auth root namespace with variant data attribute', async () => {
    const Shell = await importShell()
    const wrapper = mount(Shell, {
      props: { variant: 'password' },
      attachTo: document.body,
    })
    const root = wrapper.find('.spark-auth')
    expect(root.exists()).toBe(true)
    expect(root.attributes('data-variant')).toBe('password')
    wrapper.unmount()
  })

  it('renders the provided tag text', async () => {
    const Shell = await importShell()
    const wrapper = mount(Shell, {
      props: { variant: 'login', tag: '欢迎回来' },
      attachTo: document.body,
    })
    expect(wrapper.text()).toContain('欢迎回来')
    wrapper.unmount()
  })

  it('grows the spark field on the left (align=left) so the form sits on the right half (desktop split)', async () => {
    const Shell = await importShell()
    const wrapper = mount(Shell, {
      props: { variant: 'login' },
      attachTo: document.body,
    })
    const field = wrapper.find('.spark-field-stub')
    expect(field.exists()).toBe(true)
    // 任务3:动画左/表单右。桌面下引擎把生长中心放左半区(0.34w),窄屏 resolveCenterX 自动回中
    expect(field.attributes('data-align')).toBe('left')
    wrapper.unmount()
  })

  it('does not use a brand icon image as the intro (spark growth is the intro)', async () => {
    const Shell = await importShell()
    const wrapper = mount(Shell, {
      props: { variant: 'login' },
      attachTo: document.body,
    })
    // 开场不再砸一个弹跳的品牌大图标(页面已有 bar/hero 两处图标),改由火花生长起势作开场
    expect(wrapper.find('.legend-icon').exists()).toBe(false)
    wrapper.unmount()
  })

  it('intro has no legend watermark — SUBNOTIFYHUB/副标题 removed, spark growth is the only intro (①)', async () => {
    const Shell = await importShell()
    const wrapper = mount(Shell, {
      props: { variant: 'login' },
      attachTo: document.body,
    })
    // ① 删掉开场 legend 水印(SUBNOTIFYHUB 字标 + 媒体订阅控制中心副标题);火花生长本身即开场
    expect(wrapper.find('.legend').exists()).toBe(false)
    wrapper.unmount()
  })

  it('embeds an inline skin toggle inside the top bar (variant=bar), not a floating fab', async () => {
    const Shell = await importShell()
    const wrapper = mount(Shell, {
      props: { variant: 'login' },
      attachTo: document.body,
    })
    // ⑦ 切换入口下沉到 bar 的 flex 流(非浮层),避免压住 bar 内的 LIVE
    const toggle = wrapper.find('.bar .skin-toggle-stub')
    expect(toggle.exists()).toBe(true)
    expect(toggle.attributes('data-variant')).toBe('bar')
    wrapper.unmount()
  })
})
