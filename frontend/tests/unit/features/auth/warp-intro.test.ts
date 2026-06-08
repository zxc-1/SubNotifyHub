import { mount } from '@vue/test-utils'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

// WarpIntro(经典外壳)结构契约:皮肤切换入口并入 bar 流(非浮层),与 spark 外壳一致(⑥⑦)。
// 视觉由人工验收;此处只覆盖"入口下沉到 bar、不再浮层压住 LIVE"的结构契约。

// SkinToggle 替身:避免 pinia 依赖,聚焦"切换入口是否内嵌进 bar"
vi.mock('@/components/SkinToggle.vue', () => ({
  default: {
    name: 'SkinToggle',
    props: ['variant'],
    template: '<button class="skin-toggle-stub" :data-variant="variant" />',
  },
}))

async function importWarp() {
  return (await import('@/features/auth/components/WarpIntro.vue')).default
}

describe('WarpIntro', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn((q: string) => ({
        matches: true, // reduced-motion → 跳过开场,直接进 scene(bar 可见)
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

  it('embeds an inline skin toggle inside the top bar (variant=bar)', async () => {
    const Warp = await importWarp()
    const wrapper = mount(Warp, { props: { variant: 'login' }, attachTo: document.body })
    const toggle = wrapper.find('.bar .skin-toggle-stub')
    expect(toggle.exists()).toBe(true)
    expect(toggle.attributes('data-variant')).toBe('bar')
    wrapper.unmount()
  })
})
