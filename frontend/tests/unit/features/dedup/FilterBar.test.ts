// Dedup FilterBar 单元测试
// 重点覆盖路径搜索输入已经接入 debounce，避免每次按键立即刷新列表。

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import FilterBar from '@/features/dedup/components/FilterBar.vue'

const mockStore = {
  groups: {
    filters: { media_type: '', match_type: '', path_filter: '' },
    sort: 'reclaimable_size:desc',
    density: 'card',
  },
  kpi: { groups: 0, files: 0, reclaimable: 0 },
  setGroupsFilter: vi.fn(),
  setGroupsSort: vi.fn(),
}

vi.mock('@/features/dedup/store', () => ({
  useDedupStore: () => mockStore,
}))

vi.mock('@/components/Icon.vue', () => ({
  default: { template: '<span data-test="icon" />' },
}))

vi.mock('@/components/FilterChip.vue', () => ({
  default: {
    props: ['modelValue', 'label', 'options'],
    emits: ['update:modelValue'],
    template: '<button type="button" class="filter-chip-stub">{{ label }}</button>',
  },
}))

describe('Dedup FilterBar', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    mockStore.groups.filters.path_filter = ''
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('路径筛选输入 debounce 后才刷新分组列表', async () => {
    const wrapper = mount(FilterBar)
    const input = wrapper.find('input[aria-label="按路径筛选重复组"]')

    ;(input.element as HTMLInputElement).value = '/media/a'
    await input.trigger('input')
    ;(input.element as HTMLInputElement).value = '/media/ab'
    await input.trigger('input')

    expect(mockStore.setGroupsFilter).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(299)
    expect(mockStore.setGroupsFilter).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1)
    expect(mockStore.setGroupsFilter).toHaveBeenCalledTimes(1)
    expect(mockStore.setGroupsFilter).toHaveBeenCalledWith('path_filter', '/media/ab')
  })

  it('change 事件立即 flush 且不会被后续 debounce 重复提交相同值', async () => {
    const wrapper = mount(FilterBar)
    const input = wrapper.find('input[aria-label="按路径筛选重复组"]')

    await input.setValue('/media/movie')
    await input.trigger('change')

    expect(mockStore.setGroupsFilter).toHaveBeenCalledTimes(1)
    expect(mockStore.setGroupsFilter).toHaveBeenCalledWith('path_filter', '/media/movie')

    await vi.advanceTimersByTimeAsync(300)
    expect(mockStore.setGroupsFilter).toHaveBeenCalledTimes(1)
  })
})
