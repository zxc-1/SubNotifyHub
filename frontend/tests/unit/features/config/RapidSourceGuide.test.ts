import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import RapidSourceGuide from '@/features/config/components/RapidSourceGuide.vue'
import { manualGuide, type ManualGuide } from '@/features/config/rapidSourceGuides'

const toastInfo = vi.hoisted(() => vi.fn())
const toastError = vi.hoisted(() => vi.fn())
vi.mock('@/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: toastError, info: toastInfo, warn: vi.fn() }),
}))

const mounted: VueWrapper[] = []
function mountGuide(guide: ManualGuide, props: Record<string, unknown> = {}) {
  const wrapper = mount(RapidSourceGuide, { props: { guide, open: true, ...props } })
  mounted.push(wrapper)
  return wrapper
}

afterEach(() => {
  while (mounted.length) mounted.pop()!.unmount()
  vi.clearAllMocks()
})

describe('RapidSourceGuide', () => {
  it('按顺序渲染步骤，反引号内容显示为代码，官网链接新窗口打开', () => {
    const wrapper = mountGuide(manualGuide('quark')!)
    const steps = wrapper.findAll('ol > li')
    expect(steps).toHaveLength(4)
    expect(steps[0]!.text()).toContain('夸克网盘网页版')
    expect(steps[2]!.find('code').text()).toBe('clouddrive')
    expect(wrapper.text()).toContain('__pus')
    const link = wrapper.get('a[data-action="open-site"]')
    expect(link.attributes('href')).toBe('https://pan.quark.cn/')
    expect(link.attributes('target')).toBe('_blank')
    expect(link.attributes('rel')).toContain('noopener')
    expect(link.text()).toContain('pan.quark.cn')
  })

  it('控制台命令可一键复制原文，成功给提示', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    const wrapper = mountGuide(manualGuide('aliyun')!)
    const copy = wrapper.findAll('button[data-action="copy-command"]')
    expect(copy).toHaveLength(1)
    await copy[0]!.trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith(
      "copy(JSON.parse(localStorage.getItem('token')).refresh_token)",
    )
    expect(toastInfo).toHaveBeenCalledWith('命令已复制')
  })

  it('剪贴板被拒绝时给出错误提示', async () => {
    Object.assign(navigator, {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error('denied')) },
    })
    const wrapper = mountGuide(manualGuide('pikpak')!)
    await wrapper.get('button[data-action="copy-command"]').trigger('click')
    await flushPromises()
    expect(toastError).toHaveBeenCalledWith('复制失败：浏览器拒绝访问剪贴板')
  })

  it('open 控制默认展开；可扫码的来源先提示扫码更省事', () => {
    const closed = mountGuide(manualGuide('baidu')!, { open: false, hasQr: true })
    expect(closed.get('details').attributes('open')).toBeUndefined()
    expect(closed.text()).toContain('扫码')
    const open = mountGuide(manualGuide('thunder')!, { open: true, hasQr: false })
    expect(open.get('details').attributes('open')).toBeDefined()
    expect(open.find('[data-test="qr-tip"]').exists()).toBe(false)
  })

  it('步骤按纯文本渲染，不解析 HTML', () => {
    const wrapper = mountGuide({
      site: 'https://pan.quark.cn/',
      steps: ['<img src=x onerror=alert(1)> 打开', '第二步', '第三步'],
    })
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.get('ol > li').text()).toContain('<img src=x onerror=alert(1)>')
  })
})
