import { mount } from '@vue/test-utils'
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useAppStore } from '@/stores/app'

// 首页顶栏皮肤切换入口:与登录页 SkinToggle 共用 SkinIcon 两态符号(⑥),
// 图标随当前皮肤切换形态(反映状态),不再是与主题键雷同的静态太阳图标。
vi.mock('vue-router', () => ({
  useRoute: () => ({ path: '/dashboard' }),
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('@/composables/useCmdPalette', () => ({
  useCmdPalette: () => ({ open: vi.fn() }),
}))
vi.mock('@/features/auth/api', () => ({
  useAuthApi: () => ({ logout: vi.fn() }),
}))

async function importTopBar() {
  return (await import('@/components/TopBar.vue')).default
}

describe('TopBar · skin toggle', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
  })

  it('uses the shared two-state SkinIcon, reflecting the current skin', async () => {
    const TopBar = await importTopBar()
    const store = useAppStore()
    const wrapper = mount(TopBar, {
      global: { stubs: { 'router-link': true, RouterLink: true } },
      attachTo: document.body,
    })
    const skinBtn = wrapper.find('button.skin-toggle')
    expect(skinBtn.exists()).toBe(true)
    expect(skinBtn.find('[data-skin-variant="classic"]').exists()).toBe(true)
    store.setSkin('spark')
    await wrapper.vm.$nextTick()
    expect(skinBtn.find('[data-skin-variant="spark"]').exists()).toBe(true)
    wrapper.unmount()
  })
})
