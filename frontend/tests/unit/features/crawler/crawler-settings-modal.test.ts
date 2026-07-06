// tests/unit/features/crawler/crawler-settings-modal.test.ts — 设置弹窗外部搜索站点分组（P1-B）
// 覆盖：渲染搜索站点分组、加/删行、恢复默认、保存 payload（含 searchProviders + 保留投递设置）、
// 保存走 store.saveSettingsPatch（成功后 store 立即应用，不整页刷新）。

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

import { DEFAULT_SEARCH_PROVIDERS } from '@/features/crawler/searchProviders'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

// 受控 mock store：settings 为已加载态，searchProviders 预置默认。
const storeState = {
  settings: {
    defaults: { target: '115', save_path: '/save/115', save_path_115: '/save/115' },
    browser_type: 'chromium',
    notify_enabled: true,
    searchProviders: [{ name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' }],
  } as Record<string, unknown>,
  searchProviders: [{ name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' }],
  loadSettings: vi.fn().mockResolvedValue(undefined),
  saveSettingsPatch: vi.fn().mockResolvedValue({ ok: true }),
  applySettings: vi.fn(),
}

vi.mock('@/features/crawler/store', () => ({
  useCrawlerStore: () => storeState,
}))

const CrawlerSettingsModal = (
  await import('@/features/crawler/components/CrawlerSettingsModal.vue')
).default

function mountModal() {
  return mount(CrawlerSettingsModal, {
    props: { open: true },
    global: { stubs: { teleport: true } },
  })
}

async function openAndSettle() {
  const wrapper = mountModal()
  await flushPromises()
  return wrapper
}

describe('CrawlerSettingsModal external search providers (P1-B)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    storeState.searchProviders = [{ name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' }]
  })

  it('loads settings via the store on open', async () => {
    await openAndSettle()
    expect(storeState.loadSettings).toHaveBeenCalled()
  })

  it('renders the 外部搜索站点 group with a row per provider', async () => {
    const wrapper = await openAndSettle()
    expect(wrapper.text()).toContain('外部搜索站点')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(1)
  })

  it('adds an empty provider row on 添加站点', async () => {
    const wrapper = await openAndSettle()
    await wrapper.get('[data-test="search-provider-add"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(2)
  })

  it('removes a provider row on the row delete button', async () => {
    const wrapper = await openAndSettle()
    await wrapper.get('[data-test="search-provider-remove"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(0)
  })

  it('restores default providers on 恢复默认', async () => {
    const wrapper = await openAndSettle()
    await wrapper.get('[data-test="search-provider-remove"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(0)
    await wrapper.get('[data-test="search-provider-restore"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(
      DEFAULT_SEARCH_PROVIDERS.length,
    )
  })

  it('saves searchProviders through store.saveSettingsPatch', async () => {
    const wrapper = await openAndSettle()
    await wrapper.get('[data-test="search-provider-add"]').trigger('click')
    const rows = wrapper.findAll('[data-test="search-provider-row"]')
    const newRow = rows[rows.length - 1]
    await newRow.get('[data-test="search-provider-name"]').setValue('Custom')
    await newRow.get('[data-test="search-provider-url"]').setValue('https://custom.test/%s')

    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    expect(storeState.saveSettingsPatch).toHaveBeenCalledTimes(1)
    const patch = storeState.saveSettingsPatch.mock.calls[0][0] as {
      searchProviders?: Array<{ name: string; url: string }>
    }
    expect(patch.searchProviders).toEqual([
      { name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' },
      { name: 'Custom', url: 'https://custom.test/%s' },
    ])
  })

  it('keeps delivery settings in the save payload (does not clear them)', async () => {
    const wrapper = await openAndSettle()
    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    const patch = storeState.saveSettingsPatch.mock.calls[0][0] as Record<string, unknown>
    expect(patch.target).toBe('115')
    expect(patch.browser_type).toBe('chromium')
    expect(patch.notify_enabled).toBe(true)
  })

  it('drops invalid provider rows from the save payload', async () => {
    const wrapper = await openAndSettle()
    await wrapper.get('[data-test="search-provider-add"]').trigger('click')
    const rows = wrapper.findAll('[data-test="search-provider-row"]')
    const newRow = rows[rows.length - 1]
    await newRow.get('[data-test="search-provider-name"]').setValue('NoPlaceholder')
    await newRow.get('[data-test="search-provider-url"]').setValue('https://custom.test/search')

    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    const patch = storeState.saveSettingsPatch.mock.calls[0][0] as {
      searchProviders?: Array<{ name: string; url: string }>
    }
    expect(patch.searchProviders).toEqual([
      { name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' },
    ])
  })
})
