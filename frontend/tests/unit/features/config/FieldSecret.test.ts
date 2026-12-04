// FieldSecret：已保存的密钥「留空保持不变」，只有点「清除」才会在保存时删除。
import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import FieldSecret from '@/features/config/components/FieldSecret.vue'

const cleanup: Array<() => void> = []

async function mountSecret(saved: string) {
  const pinia = createPinia()
  const wrapper = mount(FieldSecret, {
    props: { id: 'settings_emby_api_key', label: 'API Key' },
    global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  const store = useConfigStore(pinia)
  store.original.settings_emby_api_key = saved
  store.current.settings_emby_api_key = saved
  await nextTick()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper: wrapper as VueWrapper, store }
}

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  localStorage.clear()
})

describe('FieldSecret', () => {
  it('does not put the masked value into the input; says it is already set', async () => {
    const { wrapper } = await mountSecret('abcd****wxyz')
    const input = wrapper.get('#settings_emby_api_key')

    expect((input.element as HTMLInputElement).value).toBe('')
    expect(input.attributes('placeholder')).toContain('已设置')
  })

  it('erasing newly typed text goes back to "unchanged" instead of deleting the saved secret', async () => {
    const { wrapper, store } = await mountSecret('abcd****wxyz')
    const input = wrapper.get('#settings_emby_api_key')

    await input.setValue('new-secret')
    expect(store.dirtyKeys).toEqual(['settings_emby_api_key'])

    await input.setValue('')
    expect(store.dirtyKeys).toEqual([])
    expect(store.current.settings_emby_api_key).toBe('abcd****wxyz')
  })

  it('deletes only through the explicit clear action, which can be undone before saving', async () => {
    const { wrapper, store } = await mountSecret('abcd****wxyz')

    await wrapper.get('[data-action="clear-secret"]').trigger('click')
    expect(store.current.settings_emby_api_key).toBe('')
    expect(store.dirtyKeys).toEqual(['settings_emby_api_key'])
    expect(wrapper.get('#settings_emby_api_key').attributes('placeholder')).toContain('保存时清除')

    await wrapper.get('[data-action="undo-clear-secret"]').trigger('click')
    expect(store.dirtyKeys).toEqual([])
  })

  it('behaves as a plain input when nothing is saved yet', async () => {
    const { wrapper, store } = await mountSecret('')
    const input = wrapper.get('#settings_emby_api_key')

    await input.setValue('typed')
    expect(store.current.settings_emby_api_key).toBe('typed')
    expect((input.element as HTMLInputElement).value).toBe('typed')
    expect(wrapper.find('[data-action="clear-secret"]').exists()).toBe(false)
  })
})
