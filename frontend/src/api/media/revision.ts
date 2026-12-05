// api/media/revision.ts —— 按对象记住已见过的 revision，丢弃迟到的旧事件
// 事件流和列表读取会交错到达（先读列表再订阅时，中间的事件会重复），后端约定客户端只接受更大的版本。

export class RevisionGate {
  private readonly seen = new Map<string, number>()

  /** 这次的 revision 比已知的大才返回 true；没有 revision 的事件（如 log.recorded）照常接受。 */
  accept(key: string, revision: unknown): boolean {
    if (typeof revision !== 'number' || !Number.isFinite(revision)) return true
    const current = this.seen.get(key)
    if (current !== undefined && revision <= current) return false
    this.seen.set(key, revision)
    return true
  }

  /** 已知的最大 revision；对象已经从界面上移走（例如任务结束）时，靠它挡住迟到的旧列表。 */
  peek(key: string): number | undefined {
    return this.seen.get(key)
  }

  /** 重新读列表或详情后，以服务端当前的版本为准（可能比之前记下的小，例如对象被重建）。 */
  set(key: string, revision: number): void {
    this.seen.set(key, revision)
  }

  clear(): void {
    this.seen.clear()
  }
}
