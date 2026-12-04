import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

// 顶栏按原生媒体后端能力表切换导航：不可用时和原来一样，可用时拆成「媒体 / 任务」
const route = { path: '/admin/rapid' }
vi.mock('vue-router', () => ({ useRoute: () => route }))
vi.mock('@/composables/useCmdPalette', () => ({ useCmdPalette: () => ({ open: vi.fn() }) }))
vi.mock('@/features/auth/api', () => ({ useAuthApi: () => ({ logout: vi.fn() }) }))

const capabilities = vi.fn()
vi.mock('@/api/media/system', () => ({
  tryUseMediaSystemApi: () => ({ capabilities }),
}))

const { default: TopBar } = await import('@/components/TopBar.vue')
const { ApiError } = await import('@/api/errors')

const RouterLinkStub = {
  props: ['to'],
  template: '<a :href="to" :class="$attrs.class"><slot /></a>',
}

async function mountTopBar() {
  const wrapper = mount(TopBar, {
    global: { stubs: { RouterLink: RouterLinkStub, 'router-link': RouterLinkStub } },
  })
  await flushPromises()
  return wrapper
}

describe('TopBar · 主导航', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    capabilities.mockReset()
  })

  it('后端没有原生接口（404）时导航和原来一样', async () => {
    capabilities.mockRejectedValue(new ApiError('Not Found', 404, 'NOT_FOUND'))
    const wrapper = await mountTopBar()
    const links = wrapper.findAll('#mainNav a')
    expect(links.map((a) => a.text())).toEqual(['首页', '媒体管理', 'NSFW', '配置'])
    expect(wrapper.find('#mainNav a.active').text()).toBe('媒体管理')
    wrapper.unmount()
  })

  it('原生后端可用时顶栏是「首页 · 媒体 · 任务 · NSFW · 配置」，秒传页高亮「任务」', async () => {
    capabilities.mockResolvedValue({ enabled: true, subscription_backend: 'native', features: {} })
    const wrapper = await mountTopBar()
    const links = wrapper.findAll('#mainNav a')
    expect(links.map((a) => a.text())).toEqual(['首页', '媒体', '任务', 'NSFW', '配置'])
    expect(links.find((a) => a.text() === '任务')?.attributes('href')).toBe('/admin/tasks')
    expect(wrapper.find('#mainNav a.active').text()).toBe('任务')
    wrapper.unmount()
  })
})
