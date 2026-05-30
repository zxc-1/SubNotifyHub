// tests/unit/composables/useVirtualList.test.ts
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { ref, nextTick } from 'vue'
import { useVirtualList } from '@/composables/useVirtualList'

describe('useVirtualList', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  it('返回正确的接口', () => {
    const items = ref([1, 2, 3, 4, 5])
    const result = useVirtualList({ items, itemHeight: 100 })

    expect(result).toHaveProperty('containerRef')
    expect(result).toHaveProperty('visibleItems')
    expect(result).toHaveProperty('containerStyle')
    expect(result).toHaveProperty('wrapperStyle')
  })

  it('初始状态显示第一屏的项', async () => {
    const items = ref(Array.from({ length: 100 }, (_, i) => i))
    const result = useVirtualList({
      items,
      itemHeight: 100,
      containerHeight: 600,
      overscan: 2,
    })

    await nextTick()

    // 容器高度 600px，项高度 100px，可见 6 项 + overscan 2 项 = 8 项
    expect(result.visibleItems.value.length).toBeGreaterThan(0)
    expect(result.visibleItems.value.length).toBeLessThanOrEqual(10)
  })

  it('容器样式包含高度和 overflow', () => {
    const items = ref([1, 2, 3])
    const result = useVirtualList({
      items,
      itemHeight: 100,
      containerHeight: 600,
    })

    expect(result.containerStyle.value).toMatchObject({
      height: '600px',
      overflow: 'auto',
      position: 'relative',
    })
  })

  it('包裹层样式包含 padding', () => {
    const items = ref(Array.from({ length: 100 }, (_, i) => i))
    const result = useVirtualList({
      items,
      itemHeight: 100,
      containerHeight: 600,
    })

    expect(result.wrapperStyle.value).toHaveProperty('paddingTop')
    expect(result.wrapperStyle.value).toHaveProperty('paddingBottom')
  })

  it('items 变化时重置滚动位置', async () => {
    const items = ref([1, 2, 3])
    const result = useVirtualList({ items, itemHeight: 100 })

    // 模拟容器元素
    const mockElement = {
      scrollTop: 500,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }
    result.containerRef.value = mockElement as unknown as HTMLElement

    // 改变 items
    items.value = [4, 5, 6, 7, 8]
    await nextTick()

    // scrollTop 应该被重置为 0
    expect(mockElement.scrollTop).toBe(0)
  })

  it('visibleItems 包含正确的 index 和 data', async () => {
    const items = ref(['a', 'b', 'c', 'd', 'e'])
    const result = useVirtualList({
      items,
      itemHeight: 100,
      containerHeight: 300,
      overscan: 1,
    })

    await nextTick()

    result.visibleItems.value.forEach((item) => {
      expect(item).toHaveProperty('index')
      expect(item).toHaveProperty('data')
      expect(typeof item.index).toBe('number')
      expect(items.value).toContain(item.data)
    })
  })
})
