// tests/unit/features/crawler/crawler-settings-modal.test.ts — crawler 快捷设置收口
// 覆盖：移除 browser/CD2 路径编辑、115 downpaths + folders 懒加载目录树并保存 CID、
// 外部搜索默认紧凑图标+名称并把 URL 放到高级编辑、保存 payload 不回写 browser_type。

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

import { DEFAULT_SEARCH_PROVIDERS } from '@/features/crawler/searchProviders'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const crawlerApiState = {
  sources: {
    cloud115Downpaths: vi.fn(),
    cloud115Folders: vi.fn(),
  },
}

vi.mock('@/features/crawler/api', () => ({
  useCrawlerApi: () => crawlerApiState,
}))

// 受控 mock store：settings 为已加载态，searchProviders 预置默认。
const storeState = {
  settings: {
    defaults: { target: '115', directory_cid_115: null, directory_label_115: '' },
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

describe('CrawlerSettingsModal quick settings closure', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    storeState.settings = {
      defaults: { target: '115', directory_cid_115: null, directory_label_115: '' },
      browser_type: 'chromium',
      notify_enabled: true,
      searchProviders: [{ name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' }],
    }
    storeState.searchProviders = [{ name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' }]
    crawlerApiState.sources.cloud115Downpaths.mockResolvedValue({
      folders: [{ cid: 101, name: 'Offline', selected: false }],
    })
    crawlerApiState.sources.cloud115Folders.mockResolvedValue({
      cid: 101,
      offset: 0,
      limit: 200,
      total: 0,
      folders: [],
    })
  })

  it('loads settings via the store on open', async () => {
    await openAndSettle()
    expect(storeState.loadSettings).toHaveBeenCalled()
  })

  it('keeps target and notification controls but removes browser type and raw path editors', async () => {
    const wrapper = await openAndSettle()

    expect(wrapper.text()).toContain('默认投递目标')
    expect(wrapper.get('[data-test="settings-notify"]').text()).toContain('投递结果通知')
    const notifySwitch = wrapper.get('[data-test="settings-notify"] input[role="switch"]').element as HTMLInputElement
    expect(notifySwitch.checked).toBe(true)
    expect(wrapper.text()).not.toContain('浏览器类型')
    expect(wrapper.text()).not.toContain('CloudDrive2 的连接配置')
    expect(wrapper.find('#settingsSavePath').exists()).toBe(false)
  })

  it('loads 115 downpaths and shows the default-offline hint when no folder is selected', async () => {
    const wrapper = await openAndSettle()

    expect(crawlerApiState.sources.cloud115Downpaths).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-test="crawler-115-selected-path"]').text()).toContain(
      '未选择，将使用默认离线目录',
    )
    expect(wrapper.findAll('[data-test="crawler-115-root"]')).toHaveLength(1)
    expect(wrapper.get('[data-test="crawler-115-root"]').text()).toContain('Offline')
  })

  it('drills into 115 folders lazily by querying folders with the clicked cid', async () => {
    crawlerApiState.sources.cloud115Folders.mockResolvedValueOnce({
      cid: 101,
      offset: 0,
      limit: 200,
      total: 1,
      folders: [{ cid: 202, name: 'Movies' }],
    })
    const wrapper = await openAndSettle()

    await wrapper.get('[data-test="crawler-115-root"]').trigger('click')
    await flushPromises()

    expect(crawlerApiState.sources.cloud115Folders).toHaveBeenCalledWith(101)
    expect(wrapper.get('[data-test="crawler-115-folder"]').text()).toContain('Movies')

    await wrapper.get('[data-test="crawler-115-folder"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[data-test="crawler-115-selected-path"]').text()).toContain(
      '/Offline/Movies',
    )
  })

  it('renders external search rows as compact icon + name and keeps URL behind advanced editing', async () => {
    const wrapper = await openAndSettle()

    expect(wrapper.text()).toContain('外部搜索站点')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(1)
    expect(wrapper.findAll('[data-test="search-provider-url"]')).toHaveLength(0)
    expect(
      (wrapper.get('[data-test="search-provider-name"]').element as HTMLInputElement).value,
    ).toBe('JavDB')
    expect(wrapper.find('[data-test="search-provider-icon"]').exists()).toBe(true)

    await wrapper.get('[data-test="search-provider-advanced-toggle"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-url"]')).toHaveLength(1)
  })

  it('adds, removes, and restores compact search provider rows', async () => {
    const wrapper = await openAndSettle()

    await wrapper.get('[data-test="search-provider-add"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(2)

    await wrapper.get('[data-test="search-provider-remove"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(1)

    await wrapper.get('[data-test="search-provider-restore"]').trigger('click')
    expect(wrapper.findAll('[data-test="search-provider-row"]')).toHaveLength(
      DEFAULT_SEARCH_PROVIDERS.length,
    )
  })

  // normalizeSearchProviders 会静默丢掉不合法的行；填了一半的站点不能保存后悄悄消失。
  it('blocks saving and explains when a filled search provider row is invalid', async () => {
    const wrapper = await openAndSettle()

    await wrapper.get('[data-test="search-provider-add"]').trigger('click')
    const rows = wrapper.findAll('[data-test="search-provider-row"]')
    const newRow = rows[rows.length - 1]
    await newRow.get('[data-test="search-provider-name"]').setValue('Custom')
    await newRow.get('[data-test="search-provider-url"]').setValue('https://custom.test/search')

    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    expect(storeState.saveSettingsPatch).not.toHaveBeenCalled()
    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('搜索站点'))
    expect(newRow.get('[data-test="search-provider-invalid"]').text()).toContain('%s')
  })

  it('still saves when the only extra provider row is left completely empty', async () => {
    const wrapper = await openAndSettle()

    await wrapper.get('[data-test="search-provider-add"]').trigger('click')
    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    expect(storeState.saveSettingsPatch).toHaveBeenCalledTimes(1)
    const patch = storeState.saveSettingsPatch.mock.calls[0][0] as Record<string, unknown>
    expect(patch.searchProviders).toEqual([{ name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' }])
  })

  it('saves null 115 directory cid when no folder is selected', async () => {
    const wrapper = await openAndSettle()

    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    const patch = storeState.saveSettingsPatch.mock.calls[0][0] as Record<string, unknown>
    expect(patch.target).toBe('115')
    expect(patch.directory_cid_115).toBeNull()
    expect(patch.directory_label_115).toBe('')
    expect(patch.save_path).toBeUndefined()
    expect(patch.save_path_115).toBeUndefined()
    expect(patch.save_path_cd2).toBeUndefined()
  })

  it('saves target, 115 selected cid/label, notifications, and providers without browser_type', async () => {
    crawlerApiState.sources.cloud115Folders.mockResolvedValueOnce({
      cid: 101,
      offset: 0,
      limit: 200,
      total: 1,
      folders: [{ cid: 202, name: 'Movies' }],
    })
    const wrapper = await openAndSettle()

    await wrapper.get('[data-test="crawler-115-root"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-test="crawler-115-folder"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-test="search-provider-add"]').trigger('click')
    const rows = wrapper.findAll('[data-test="search-provider-row"]')
    const newRow = rows[rows.length - 1]
    await newRow.get('[data-test="search-provider-name"]').setValue('Custom')
    // 新加的行要填 URL，添加后直接展开 URL 模板，不用再点「高级编辑」
    expect(newRow.find('[data-test="search-provider-url"]').exists()).toBe(true)
    await newRow.get('[data-test="search-provider-url"]').setValue('https://custom.test/%s')

    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    expect(storeState.saveSettingsPatch).toHaveBeenCalledTimes(1)
    const patch = storeState.saveSettingsPatch.mock.calls[0][0] as Record<string, unknown>
    expect(patch.target).toBe('115')
    expect(patch.directory_cid_115).toBe(202)
    expect(patch.directory_label_115).toBe('/Offline/Movies')
    expect(patch.notify_enabled).toBe(true)
    expect(patch.browser_type).toBeUndefined()
    expect(patch.save_path).toBeUndefined()
    expect(patch.save_path_115).toBeUndefined()
    expect(patch.save_path_cd2).toBeUndefined()
    expect(patch.searchProviders).toEqual([
      { name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' },
      { name: 'Custom', url: 'https://custom.test/%s' },
    ])
  })
})
