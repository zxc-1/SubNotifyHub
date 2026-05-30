// composables/useVirtualList.ts —— 简单虚拟滚动实现
// 用于大列表优化，只渲染可见区域 + overscan 缓冲区

import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'

export interface VirtualListOptions<T> {
  /** 数据源 */
  items: Ref<T[]>
  /** 每项固定高度（px） */
  itemHeight: number
  /** 上下缓冲区项数，默认 5 */
  overscan?: number
  /** 容器高度（px），默认 600 */
  containerHeight?: number
}

export interface VirtualListReturn<T> {
  /** 容器 ref，绑定到滚动容器 */
  containerRef: Ref<HTMLElement | null>
  /** 当前可见的项（含 overscan） */
  visibleItems: Ref<Array<{ index: number; data: T }>>
  /** 容器样式（设置高度和 overflow） */
  containerStyle: Ref<Record<string, string>>
  /** 内部包裹层样式（撑开总高度 + padding 偏移） */
  wrapperStyle: Ref<Record<string, string>>
}

export function useVirtualList<T>(options: VirtualListOptions<T>): VirtualListReturn<T> {
  const { items, itemHeight, overscan = 5, containerHeight = 600 } = options

  const containerRef = ref<HTMLElement | null>(null)
  const scrollTop = ref(0)

  // 总高度
  const totalHeight = computed(() => items.value.length * itemHeight)

  // 可见范围
  const visibleRange = computed(() => {
    const start = Math.floor(scrollTop.value / itemHeight)
    const visibleCount = Math.ceil(containerHeight / itemHeight)
    const end = start + visibleCount

    // 加上 overscan 缓冲
    const startWithOverscan = Math.max(0, start - overscan)
    const endWithOverscan = Math.min(items.value.length, end + overscan)

    return { start: startWithOverscan, end: endWithOverscan }
  })

  // 可见项
  const visibleItems = computed(() => {
    const { start, end } = visibleRange.value
    const result: Array<{ index: number; data: T }> = []
    for (let i = start; i < end; i++) {
      if (items.value[i] !== undefined) {
        result.push({ index: i, data: items.value[i] })
      }
    }
    return result
  })

  // 容器样式
  const containerStyle = computed(() => ({
    height: `${containerHeight}px`,
    overflow: 'auto',
    position: 'relative',
  }))

  // 包裹层样式（用 padding 撑开空间）
  const wrapperStyle = computed(() => {
    const { start } = visibleRange.value
    const offsetY = start * itemHeight
    return {
      paddingTop: `${offsetY}px`,
      paddingBottom: `${Math.max(0, totalHeight.value - offsetY - visibleItems.value.length * itemHeight)}px`,
    }
  })

  // 滚动监听
  function onScroll(e: Event): void {
    const target = e.target as HTMLElement
    scrollTop.value = target.scrollTop
  }

  // 挂载/卸载
  onMounted(() => {
    const el = containerRef.value
    if (el) {
      el.addEventListener('scroll', onScroll, { passive: true })
    }
  })

  onBeforeUnmount(() => {
    const el = containerRef.value
    if (el) {
      el.removeEventListener('scroll', onScroll)
    }
  })

  // 当 items 变化时重置滚动位置（可选）
  watch(
    () => items.value.length,
    () => {
      if (containerRef.value) {
        containerRef.value.scrollTop = 0
        scrollTop.value = 0
      }
    },
  )

  return {
    containerRef,
    visibleItems,
    containerStyle,
    wrapperStyle,
  }
}
