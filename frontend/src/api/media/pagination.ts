// api/media/pagination.ts —— 原生媒体后端的游标分页列表
// 列表响应是 {items, next_cursor, total}；total 常为 null（后端不承诺总数），界面只说「已加载 N 条」。
// 游标绑定筛选条件：筛选一变就从头读，旧请求晚到的结果直接丢弃。
import { computed, ref, shallowRef } from 'vue'

export interface CursorPage<T> {
  items: T[]
  next_cursor?: string | null
  total?: number | null
}

export type PageFetcher<T, P> = (
  params: P,
  cursor: string | null,
  signal: AbortSignal,
) => Promise<CursorPage<T>>

export function useCursorList<T, P>(fetchPage: PageFetcher<T, P>, initialParams: P) {
  const items = shallowRef<T[]>([])
  const nextCursor = ref<string | null>(null)
  const total = ref<number | null>(null)
  const loading = ref(false)
  const loaded = ref(false)
  const error = ref<unknown>(null)
  const hasMore = computed(() => nextCursor.value !== null)

  let params = initialParams
  let generation = 0
  let controller: AbortController | null = null
  let lastWasAppend = false

  async function load(append: boolean): Promise<void> {
    const current = ++generation
    controller?.abort('superseded')
    controller = new AbortController()
    lastWasAppend = append
    loading.value = true
    error.value = null
    try {
      const page = await fetchPage(params, append ? nextCursor.value : null, controller.signal)
      if (current !== generation) return
      items.value = append ? [...items.value, ...page.items] : page.items
      nextCursor.value = page.next_cursor ?? null
      total.value = page.total ?? null
      loaded.value = true
    } catch (err) {
      if (current !== generation) return
      error.value = err
    } finally {
      if (current === generation) loading.value = false
    }
  }

  /** 从第一页重新读；传入新的筛选条件时一并替换。 */
  function reset(next?: P): Promise<void> {
    if (next !== undefined) params = next
    nextCursor.value = null
    return load(false)
  }

  function loadMore(): Promise<void> {
    if (nextCursor.value === null || loading.value) return Promise.resolve()
    return load(true)
  }

  /** 出错后再试：上次是加载更多就用同一个游标，否则从头读。 */
  function retry(): Promise<void> {
    return load(lastWasAppend && nextCursor.value !== null)
  }

  /** 按事件更新已加载的对象，不发请求。 */
  function replace(update: (current: T[]) => T[]): void {
    items.value = update(items.value)
  }

  return {
    items,
    nextCursor,
    total,
    loading,
    loaded,
    error,
    hasMore,
    reset,
    loadMore,
    retry,
    replace,
  }
}

/** automation-tasks 等接口还是 offset 分页（后端 B10 之前），转成游标页统一处理。 */
export function fromOffsetPage<T>(page: {
  items: T[]
  total?: number | null
  next_offset?: number | null
}): CursorPage<T> {
  return {
    items: page.items,
    next_cursor:
      page.next_offset === null || page.next_offset === undefined ? null : String(page.next_offset),
    total: page.total ?? null,
  }
}
