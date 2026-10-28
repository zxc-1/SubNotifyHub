import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import RapidRuntimeTuning from '@/features/config/components/RapidRuntimeTuning.vue'
import { useConfigStore } from '@/features/config/store'

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({ markSynced: vi.fn(), onRefresh: () => vi.fn() }),
}))
vi.mock('@/features/config/api', () => ({
  useConfigApi: () => ({ config: { load: vi.fn(), save: vi.fn() }, tests: {} }),
}))

const CONCURRENCY = 'cloud115_rapid_batch_max_concurrency'
const TTL = 'cloud115_rapid_temp_resource_ttl_seconds'
const CLEANUP = 'cloud115_rapid_cleanup_batch_size'
const INTERVAL = 'cloud115_rapid_cleanup_interval_seconds'
const SPOOL_MAX = 'cloud115_rapid_spool_max_bytes'
const SPOOL_FREE = 'cloud115_rapid_spool_min_free_bytes'
const GIB = 1024 ** 3

function setup(values: Record<string, unknown> = { [CONCURRENCY]: 2, [TTL]: 3600, [CLEANUP]: 20 }) {
  const store = useConfigStore()
  Object.assign(store.original, values)
  Object.assign(store.current, values)
  return { store, wrapper: mount(RapidRuntimeTuning) }
}

beforeEach(() => {
  localStorage.clear()
  setActivePinia(createPinia())
})

describe('RapidRuntimeTuning', () => {
  it('并发滑杆 1–8，拖动写入 store 并更新读数', async () => {
    const { store, wrapper } = setup()
    const slider = wrapper.get(`input[type="range"]#${CONCURRENCY}`)
    expect(slider.attributes('min')).toBe('1')
    expect(slider.attributes('max')).toBe('8')
    await slider.setValue('5')
    expect(store.current[CONCURRENCY]).toBe(5)
    expect(wrapper.get('[data-tuning="concurrency"] .rapid-tune-value').text()).toContain('5')
  })

  it('TTL 预设按钮写入秒数并以人类可读时长展示', async () => {
    const { store, wrapper } = setup()
    expect(wrapper.get('[data-tuning="ttl"] .rapid-tune-value').text()).toBe('1 小时')
    expect(wrapper.get('button[data-ttl="3600"]').attributes('aria-pressed')).toBe('true')
    await wrapper.get('button[data-ttl="21600"]').trigger('click')
    expect(store.current[TTL]).toBe(21600)
    expect(wrapper.get('[data-tuning="ttl"] .rapid-tune-value').text()).toBe('6 小时')
    expect(wrapper.get('button[data-ttl="21600"]').attributes('aria-pressed')).toBe('true')
  })

  it('TTL 自定义输入至少 60 秒', async () => {
    const { store, wrapper } = setup()
    const input = wrapper.get(`input#${TTL}`)
    await input.setValue('10')
    await input.trigger('change')
    expect(store.current[TTL]).toBe(60)
    await input.setValue('7200')
    await input.trigger('change')
    expect(store.current[TTL]).toBe(7200)
  })

  it('清理批大小步进器 1–500，手输越界被夹住', async () => {
    const { store, wrapper } = setup({ [CONCURRENCY]: 2, [TTL]: 3600, [CLEANUP]: 1 })
    expect(wrapper.get('button[data-action="cleanup-dec"]').attributes('disabled')).toBeDefined()
    await wrapper.get('button[data-action="cleanup-inc"]').trigger('click')
    expect(store.current[CLEANUP]).toBe(2)
    const input = wrapper.get(`input#${CLEANUP}`)
    await input.setValue('9999')
    await input.trigger('change')
    expect(store.current[CLEANUP]).toBe(500)
  })

  it('后台清理：间隔预设 + 自定义（1–86400 秒），读数合并间隔与批大小', async () => {
    const { store, wrapper } = setup({
      [CONCURRENCY]: 2,
      [TTL]: 3600,
      [CLEANUP]: 20,
      [INTERVAL]: 300,
    })
    const tile = () => wrapper.get('[data-tuning="cleanup"]')
    expect(tile().get('.rapid-tune-value').text()).toBe('每 5 分钟 · 20 项')
    expect(wrapper.get('button[data-interval="300"]').attributes('aria-pressed')).toBe('true')
    await wrapper.get('button[data-interval="900"]').trigger('click')
    expect(store.current[INTERVAL]).toBe(900)
    expect(tile().get('.rapid-tune-value').text()).toBe('每 15 分钟 · 20 项')

    const input = wrapper.get(`input#${INTERVAL}`)
    await input.setValue('0')
    await input.trigger('change')
    expect(store.current[INTERVAL]).toBe(1)
    await input.setValue('999999')
    await input.trigger('change')
    expect(store.current[INTERVAL]).toBe(86400)
  })

  it('本地缓存：按 GB 展示与输入，写回字节；上限至少 1 GB，预留可为 0', async () => {
    const { store, wrapper } = setup({
      [CONCURRENCY]: 2,
      [TTL]: 3600,
      [CLEANUP]: 20,
      [SPOOL_MAX]: 100 * GIB,
      [SPOOL_FREE]: GIB,
    })
    const tile = () => wrapper.get('[data-tuning="spool"]')
    expect(tile().get('.rapid-tune-value').text()).toBe('上限 100 GB · 预留 1 GB')
    expect(wrapper.get('button[data-spool="100"]').attributes('aria-pressed')).toBe('true')

    await wrapper.get('button[data-spool="200"]').trigger('click')
    expect(store.current[SPOOL_MAX]).toBe(200 * GIB)

    const max = wrapper.get(`input#${SPOOL_MAX}`)
    await max.setValue('0.2')
    await max.trigger('change')
    expect(store.current[SPOOL_MAX]).toBe(GIB)
    await max.setValue('12.5')
    await max.trigger('change')
    expect(store.current[SPOOL_MAX]).toBe(Math.round(12.5 * GIB))
    expect(tile().get('.rapid-tune-value').text()).toBe('上限 12.5 GB · 预留 1 GB')

    const free = wrapper.get(`input#${SPOOL_FREE}`)
    await free.setValue('0')
    await free.trigger('change')
    expect(store.current[SPOOL_FREE]).toBe(0)
  })

  it('字段缺失时显示后端默认值，但不写入 store（不制造未保存改动）', () => {
    const { store, wrapper } = setup({})
    expect(wrapper.get('[data-tuning="concurrency"] .rapid-tune-value').text()).toContain('2')
    expect(wrapper.get('[data-tuning="ttl"] .rapid-tune-value').text()).toBe('1 小时')
    expect((wrapper.get(`input#${CLEANUP}`).element as HTMLInputElement).value).toBe('20')
    expect(wrapper.get('[data-tuning="cleanup"] .rapid-tune-value').text()).toBe(
      '每 5 分钟 · 20 项',
    )
    expect(wrapper.get('[data-tuning="spool"] .rapid-tune-value').text()).toBe(
      '上限 100 GB · 预留 1 GB',
    )
    expect(store.isDirty).toBe(false)
  })
})
