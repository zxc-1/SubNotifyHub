import { describe, expect, it, vi } from 'vitest'
import { fromOffsetPage, useCursorList, type CursorPage } from '@/api/media/pagination'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (err: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

describe('useCursorList', () => {
  it('第一页、加载更多拼接，游标用完后 hasMore 为 false', async () => {
    const fetchPage = vi.fn(async (_p: { state: string }, cursor: string | null) =>
      cursor === null
        ? { items: [1, 2], next_cursor: 'c2', total: null }
        : { items: [3], next_cursor: null, total: null },
    )
    const list = useCursorList(fetchPage, { state: 'running' })
    await list.reset()
    expect(list.items.value).toEqual([1, 2])
    expect(list.hasMore.value).toBe(true)
    await list.loadMore()
    expect(list.items.value).toEqual([1, 2, 3])
    expect(list.hasMore.value).toBe(false)
    expect(fetchPage.mock.calls.map((c) => c[1])).toEqual([null, 'c2'])
    expect(list.total.value).toBeNull()
  })

  it('筛选一变就重置，旧请求晚到的结果丢弃', async () => {
    const slow = deferred<CursorPage<string>>()
    const fetchPage = vi.fn((p: { state: string }) =>
      p.state === 'old' ? slow.promise : Promise.resolve({ items: ['new'], next_cursor: null }),
    )
    const list = useCursorList(fetchPage, { state: 'old' })
    const first = list.reset()
    await list.reset({ state: 'fresh' })
    slow.resolve({ items: ['stale'], next_cursor: 'x' })
    await first
    expect(list.items.value).toEqual(['new'])
    expect(list.hasMore.value).toBe(false)
    expect(list.loading.value).toBe(false)
  })

  it('加载更多失败后 retry 用同一个游标再拉', async () => {
    const fetchPage = vi
      .fn()
      .mockResolvedValueOnce({ items: ['a'], next_cursor: 'c1' })
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValueOnce({ items: ['b'], next_cursor: null })
    const list = useCursorList(fetchPage, {})
    await list.reset()
    await list.loadMore()
    expect(list.error.value).toBeInstanceOf(Error)
    expect(list.items.value).toEqual(['a'])
    await list.retry()
    expect(list.error.value).toBeNull()
    expect(list.items.value).toEqual(['a', 'b'])
    expect(fetchPage.mock.calls.map((c) => c[1])).toEqual([null, 'c1', 'c1'])
  })

  it('加载中再点加载更多不会重复请求', async () => {
    const slow = deferred<CursorPage<number>>()
    const fetchPage = vi
      .fn()
      .mockResolvedValueOnce({ items: [1], next_cursor: 'c1' })
      .mockReturnValueOnce(slow.promise)
    const list = useCursorList(fetchPage, {})
    await list.reset()
    const more = list.loadMore()
    await list.loadMore()
    slow.resolve({ items: [2], next_cursor: null })
    await more
    expect(fetchPage).toHaveBeenCalledTimes(2)
    expect(list.items.value).toEqual([1, 2])
  })

  it('replace 用于按事件更新列表里的对象', async () => {
    const list = useCursorList(async () => ({ items: [{ id: 1, v: 1 }], next_cursor: null }), {})
    await list.reset()
    list.replace((items) => items.map((i) => ({ ...i, v: 2 })))
    expect(list.items.value).toEqual([{ id: 1, v: 2 }])
  })
})

describe('fromOffsetPage', () => {
  it('offset 分页接口转成游标页', () => {
    expect(fromOffsetPage({ items: [1], total: 5, next_offset: 1 })).toEqual({
      items: [1],
      next_cursor: '1',
      total: 5,
    })
    expect(fromOffsetPage({ items: [], total: 0, next_offset: null })).toEqual({
      items: [],
      next_cursor: null,
      total: 0,
    })
  })
})
