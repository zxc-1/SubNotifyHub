// api/cache.ts —— GET 请求级内存缓存（按 base + path + params 哈希）

interface Entry {
  value: unknown
  ts: number
  ttl: number
}

const store = new Map<string, Entry>()

export function cacheKey(method: string, url: string): string {
  return `${method}::${url}`
}

export function cacheGet<T>(key: string): T | undefined {
  const e = store.get(key)
  if (!e) return undefined
  if (Date.now() - e.ts > e.ttl) {
    store.delete(key)
    return undefined
  }
  return e.value as T
}

export function cacheSet(key: string, value: unknown, ttlMs: number): void {
  store.set(key, { value, ts: Date.now(), ttl: ttlMs })
}

export function cacheTimestamp(key: string): number | null {
  return store.get(key)?.ts ?? null
}

export function cacheClear(prefix?: string): void {
  if (!prefix) {
    store.clear()
    return
  }
  for (const k of store.keys()) {
    if (k.includes(prefix)) store.delete(k)
  }
}
