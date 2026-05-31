// tests/unit/composables/useVirtualList.test.ts
import { afterEach, describe, it, expect, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import { useVirtualList, type VirtualListReturn } from '@/composables/useVirtualList'

function withSetup<T>(factory: () => T): { result: T; unmount: () => void } {
  let result: T | undefined
  const app = createApp(
    defineComponent({
      setup() {
        result = factory()
        return () => h('div')
      },
    }),
  )
  const host = document.createElement('div')
  document.body.appendChild(host)
  app.mount(host)
  return {
    result: result as T,
    unmount: () => {
      app.unmount()
      host.remove()
    },
  }
}

describe('useVirtualList', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('返回正确的接口', () => {
    const items = ref([1, 2, 3, 4, 5])
    const { result, unmount } = withSetup(() => useVirtualList({ items, itemHeight: 100 }))

    expect(result).toHaveProperty('containerRef')
    expect(result).toHaveProperty('visibleItems')
    expect(result).toHaveProperty('containerStyle')
    expect(result).toHaveProperty('wrapperStyle')
    unmount()
  })

  it('初始状态显示第一屏的项', async () => {
    const items = ref(Array.from({ length: 100 }, (_, i) => i))
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight: 100,
        containerHeight: 600,
        overscan: 2,
      }),
    )

    await nextTick()

    // 容器高度 600px，项高度 100px，可见 6 项 + overscan 2 项 = 8 项
    expect(result.visibleItems.value.length).toBeGreaterThan(0)
    expect(result.visibleItems.value.length).toBeLessThanOrEqual(10)
    unmount()
  })

  it('容器样式包含高度和 overflow', () => {
    const items = ref([1, 2, 3])
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight: 100,
        containerHeight: 600,
      }),
    )

    expect(result.containerStyle.value).toMatchObject({
      height: '600px',
      overflow: 'auto',
      position: 'relative',
    })
    unmount()
  })

  it('包裹层样式包含 padding', () => {
    const items = ref(Array.from({ length: 100 }, (_, i) => i))
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight: 100,
        containerHeight: 600,
      }),
    )

    expect(result.wrapperStyle.value).toHaveProperty('paddingTop')
    expect(result.wrapperStyle.value).toHaveProperty('paddingBottom')
    unmount()
  })

  it('计算总高度时包含固定 gap', async () => {
    const items = ref(Array.from({ length: 5 }, (_, i) => i))
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight: 100,
        itemGap: 10,
        containerHeight: 220,
        overscan: 0,
      }),
    )

    await nextTick()

    expect(result.wrapperStyle.value.paddingTop).toBe('0px')
    expect(result.wrapperStyle.value.paddingBottom).toBe('220px')
    unmount()
  })

  it('网格模式按行数计算可见项和占位高度', async () => {
    const items = ref(Array.from({ length: 12 }, (_, i) => i))
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight: 100,
        itemGap: 10,
        itemsPerRow: 3,
        containerHeight: 100,
        overscan: 0,
      }),
    )

    await nextTick()

    expect(result.visibleItems.value.map((it) => it.index)).toEqual([0, 1, 2])
    expect(result.paddingBottom.value).toBe('330px')
    unmount()
  })

  it('items 变化时重置滚动位置', async () => {
    const items = ref([1, 2, 3])
    const { result, unmount } = withSetup<VirtualListReturn<number>>(() =>
      useVirtualList({ items, itemHeight: 100 }),
    )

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
    unmount()
  })

  it('visibleItems 包含正确的 index 和 data', async () => {
    const items = ref(['a', 'b', 'c', 'd', 'e'])
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight: 100,
        containerHeight: 300,
        overscan: 1,
      }),
    )

    await nextTick()

    result.visibleItems.value.forEach((item) => {
      expect(item).toHaveProperty('index')
      expect(item).toHaveProperty('data')
      expect(typeof item.index).toBe('number')
      expect(items.value).toContain(item.data)
    })
    unmount()
  })

  it('容器在挂载后才出现时也会绑定滚动监听', async () => {
    const items = ref(Array.from({ length: 100 }, (_, i) => i))
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight: 100,
        containerHeight: 300,
        overscan: 0,
      }),
    )
    let scrollHandler: ((event: Event) => void) | undefined
    const mockElement = {
      scrollTop: 400,
      addEventListener: vi.fn((_type: string, handler: (event: Event) => void) => {
        scrollHandler = handler
      }),
      removeEventListener: vi.fn(),
    }

    result.containerRef.value = mockElement as unknown as HTMLElement
    await nextTick()
    scrollHandler?.({ target: mockElement } as unknown as Event)

    expect(result.visibleItems.value[0]?.index).toBe(4)
    unmount()
    expect(mockElement.removeEventListener).toHaveBeenCalled()
  })

  it('支持响应式高度和 table spacer padding', async () => {
    const items = ref(Array.from({ length: 20 }, (_, i) => i))
    const itemHeight = ref(50)
    const containerHeight = ref(100)
    const { result, unmount } = withSetup(() =>
      useVirtualList({
        items,
        itemHeight,
        containerHeight,
        overscan: 0,
      }),
    )

    expect(result.containerStyle.value.height).toBe('100px')
    expect(result.visibleItems.value).toHaveLength(2)
    expect(result.paddingBottom.value).toBe('900px')

    itemHeight.value = 25
    containerHeight.value = 75
    await nextTick()

    expect(result.containerStyle.value.height).toBe('75px')
    expect(result.visibleItems.value).toHaveLength(3)
    expect(result.paddingBottom.value).toBe('425px')
    unmount()
  })
})
