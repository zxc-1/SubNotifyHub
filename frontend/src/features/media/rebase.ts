// features/media/rebase.ts —— 草稿在别处改过以后的三方合并
// STRM 设置、集成总线的原生卡片共用：保存时回 409 版本冲突，重读以后按这个合并草稿再让用户保存。

/**
 * 三方合并：自己没改的字段（草稿等于原来的）换成新的；自己改了的留着；
 * 两边都改了、改得不一样的列在 clashes（再保存会盖掉别处的）。
 */
export function rebase<T extends object>(
  before: T,
  after: T,
  draft: T,
): { draft: T; clashes: Array<keyof T> } {
  const next = { ...draft }
  const clashes: Array<keyof T> = []
  for (const key of Object.keys(after) as Array<keyof T>) {
    const mine = JSON.stringify(draft[key]) !== JSON.stringify(before[key])
    const theirs = JSON.stringify(after[key]) !== JSON.stringify(before[key])
    if (!mine) next[key] = after[key]
    else if (theirs && JSON.stringify(after[key]) !== JSON.stringify(draft[key])) clashes.push(key)
  }
  return { draft: next, clashes }
}
