// composables/useVirtualList.ts —— 简单虚拟滚动实现
// 用于大列表优化，只渲染可见区域 + overscan 缓冲区

import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'

type MaybeRef<T> = T | Ref<T>

export interface VirtualListOptions<T> {
  /** 数据源 */
  items: Ref<T[]>
  /** 每项固定高度（px） */
  itemHeight: MaybeRef<number>
  /** 上下缓冲区项数，默认 5 */
  overscan?: MaybeRef<number>
  /** 容器高度（px），默认 600 */
  containerHeight?: MaybeRef<number>
  /** 固定项之间的间距（px），默认 0；需与列表 CSS gap 保持一致 */
  itemGap?: MaybeRef<number>
  /** 每个虚拟行包含的项数，网格布局用；默认 1 */
  itemsPerRow?: MaybeRef<number>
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
  /** 顶部虚拟占位高度；table/tbody 不能直接用 padding 时可作为 spacer row 高度 */
  paddingTop: Ref<string>
  /** 底部虚拟占位高度；table/tbody 不能直接用 padding 时可作为 spacer row 高度 */
  paddingBottom: Ref<string>
}

function resolveMaybeRef(value: MaybeRef<number> | undefined, fallback: number): number {
  const raw =
    value != null && typeof value === 'object' && 'value' in value
      ? Number((value as Ref<number>).value)
      : Number(value ?? fallback)
  return Number.isFinite(raw) ? raw : fallback
}

function readViewportHeight(): number {
  if (typeof window === 'undefined') return 600
  const visualViewportHeight = Number(window.visualViewport?.height ?? 0)
  if (Number.isFinite(visualViewportHeight) && visualViewportHeight > 0) return visualViewportHeight
  const innerHeight = Number(window.innerHeight ?? 0)
  return Number.isFinite(innerHeight) && innerHeight > 0 ? innerHeight : 600
}

export function useVirtualList<T>(options: VirtualListOptions<T>): VirtualListReturn<T> {
  const { items } = options
  const itemHeightPx = computed(() => Math.max(1, resolveMaybeRef(options.itemHeight, 1)))
  const overscanCount = computed(() =>
    Math.max(0, Math.floor(resolveMaybeRef(options.overscan, 5))),
  )
  const viewportHeight = ref(readViewportHeight())
  const containerHeightPx = computed(() => {
    const fallbackHeight = Math.max(320, Math.min(720, viewportHeight.value - 160))
    return Math.max(1, resolveMaybeRef(options.containerHeight, fallbackHeight))
  })
  const itemGapPx = computed(() => Math.max(0, resolveMaybeRef(options.itemGap, 0)))
  const itemsPerRow = computed(() =>
    Math.max(1, Math.floor(resolveMaybeRef(options.itemsPerRow, 1))),
  )
  const itemStride = computed(() => itemHeightPx.value + itemGapPx.value)

  const containerRef = ref<HTMLElement | null>(null)
  const scrollTop = ref(0)
  let detachScrollListener: (() => void) | null = null

  // 总高度
  const totalHeight = computed(() => {
    const count = items.value.length
    if (count <= 0) return 0
    const rowCount = Math.ceil(count / itemsPerRow.value)
    return rowCount * itemHeightPx.value + (rowCount - 1) * itemGapPx.value
  })

  // 可见范围
  const visibleRange = computed(() => {
    const startRow = Math.floor(scrollTop.value / itemStride.value)
    const visibleRows = Math.ceil((containerHeightPx.value + itemGapPx.value) / itemStride.value)
    const endRow = startRow + visibleRows

    // 加上 overscan 缓冲
    const startWithOverscan = Math.max(0, startRow - overscanCount.value)
    const endWithOverscan = Math.min(
      Math.ceil(items.value.length / itemsPerRow.value),
      endRow + overscanCount.value,
    )

    return {
      start: startWithOverscan * itemsPerRow.value,
      end: Math.min(items.value.length, endWithOverscan * itemsPerRow.value),
      startRow: startWithOverscan,
      endRow: endWithOverscan,
    }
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
    height: `${containerHeightPx.value}px`,
    overflow: 'auto',
    position: 'relative',
  }))

  const wrapperPadding = computed(() => {
    const { startRow } = visibleRange.value
    const visibleCount = visibleItems.value.length
    const visibleRows = Math.ceil(visibleCount / itemsPerRow.value)
    const offsetY = startRow * itemStride.value
    const renderedHeight =
      visibleRows > 0
        ? visibleRows * itemHeightPx.value + Math.max(0, visibleRows - 1) * itemGapPx.value
        : 0
    return {
      paddingTop: `${offsetY}px`,
      paddingBottom: `${Math.max(0, totalHeight.value - offsetY - renderedHeight)}px`,
    }
  })
  const paddingTop = computed(() => wrapperPadding.value.paddingTop)
  const paddingBottom = computed(() => wrapperPadding.value.paddingBottom)

  // 包裹层样式（用 padding 撑开空间）
  const wrapperStyle = computed(() => ({
    paddingTop: paddingTop.value,
    paddingBottom: paddingBottom.value,
  }))

  // 滚动监听
  function onScroll(e: Event): void {
    const target = e.target as HTMLElement
    scrollTop.value = target.scrollTop
  }

  function bindScrollElement(el: HTMLElement | null): void {
    if (detachScrollListener != null) {
      detachScrollListener()
      detachScrollListener = null
    }
    if (el) {
      el.addEventListener('scroll', onScroll, { passive: true })
      detachScrollListener = () => el.removeEventListener('scroll', onScroll)
    }
  }

  function updateViewportHeight(): void {
    viewportHeight.value = readViewportHeight()
  }

  // 挂载/卸载；列表在异步加载后才渲染时，ref 会从 null 变为元素，需要动态补绑监听。
  onMounted(() => {
    bindScrollElement(containerRef.value)
    if (typeof window !== 'undefined') {
      window.addEventListener('resize', updateViewportHeight, { passive: true })
      window.visualViewport?.addEventListener('resize', updateViewportHeight)
    }
  })

  onBeforeUnmount(() => {
    bindScrollElement(null)
    if (typeof window !== 'undefined') {
      window.removeEventListener('resize', updateViewportHeight)
      window.visualViewport?.removeEventListener('resize', updateViewportHeight)
    }
  })

  watch(containerRef, (el) => bindScrollElement(el), { flush: 'post' })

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
    paddingTop,
    paddingBottom,
  }
}
