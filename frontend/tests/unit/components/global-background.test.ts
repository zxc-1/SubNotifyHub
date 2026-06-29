import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'

const routePath = ref('/dashboard')
const fetchHome = vi.fn()
const POSTER_CACHE_KEY = 'subnotifyhub:global-bg-posters:v1'

vi.mock('vue-router', () => ({
  useRoute: () => ({
    path: routePath.value,
  }),
}))

vi.mock('@/features/dashboard/api', () => ({
  useDashboardApi: () => ({ fetchHome }),
}))

describe('GlobalBackground', () => {
  beforeEach(() => {
    routePath.value = '/dashboard'
    fetchHome.mockReset()
    window.localStorage.clear()
    window.history.pushState({}, '', '/')
  })

  it('loads dashboard home posters on config page when cache is missing', async () => {
    routePath.value = '/admin/config'
    fetchHome.mockResolvedValue({ data: { poster_wall_urls: ['https://example.test/a.jpg'] } })

    const GlobalBackground = (await import('@/components/GlobalBackground.vue')).default
    const wrapper = mount(GlobalBackground)
    await flushPromises()

    expect(fetchHome).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.global-bg').classes()).toContain('is-loaded')
    expect(wrapper.findAll('.gb-tile').some((tile) => tile.attributes('style')?.includes('example.test'))).toBe(true)
  })

  it('shows cached posters on config page when browser URL is already config before router path catches up', async () => {
    routePath.value = '/'
    window.history.pushState({}, '', '/admin/config')
    window.localStorage.setItem(
      POSTER_CACHE_KEY,
      JSON.stringify({
        savedAt: Date.now(),
        urls: ['https://cache-config.example.test/a.jpg'],
      }),
    )
    fetchHome.mockReturnValue(new Promise(() => undefined))

    const GlobalBackground = (await import('@/components/GlobalBackground.vue')).default
    const wrapper = mount(GlobalBackground)
    await nextTick()

    expect(fetchHome).not.toHaveBeenCalled()
    expect(wrapper.find('.global-bg').classes()).toContain('is-loaded')
    expect(
      wrapper.findAll('.gb-tile').some((tile) => tile.attributes('style')?.includes('cache-config.example.test')),
    ).toBe(true)
  })

  it('shows fresh cached posters immediately without refetching dashboard home', async () => {
    window.localStorage.setItem(
      POSTER_CACHE_KEY,
      JSON.stringify({
        savedAt: Date.now(),
        urls: ['https://cache.example.test/a.jpg', 'https://cache.example.test/b.jpg'],
      }),
    )
    fetchHome.mockReturnValue(new Promise(() => undefined))

    const GlobalBackground = (await import('@/components/GlobalBackground.vue')).default
    const wrapper = mount(GlobalBackground)
    await nextTick()

    expect(fetchHome).not.toHaveBeenCalled()
    expect(wrapper.find('.global-bg').classes()).toContain('is-loaded')
    expect(wrapper.findAll('.gb-tile').some((tile) => tile.attributes('style')?.includes('cache.example.test'))).toBe(
      true,
    )
  })

  it('persists fresh dashboard home posters for the next page refresh', async () => {
    fetchHome.mockResolvedValue({
      data: {
        poster_wall_urls: ['https://fresh.example.test/a.jpg', 'https://fresh.example.test/b.jpg'],
      },
    })

    const GlobalBackground = (await import('@/components/GlobalBackground.vue')).default
    mount(GlobalBackground)
    await flushPromises()

    expect(JSON.parse(window.localStorage.getItem(POSTER_CACHE_KEY) || '{}')).toMatchObject({
      urls: ['https://fresh.example.test/a.jpg', 'https://fresh.example.test/b.jpg'],
    })
  })
})
