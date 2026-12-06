// features/media/byteSize.ts —— 字节数和 GiB / MiB 输入之间的换算（设计 4.6：按 2³⁰、2²⁰ 精确换算）
// 后端只收字节数；界面用 GiB、MiB 填，悬停看原始字节数。

export const GIB = 2 ** 30
export const MIB = 2 ** 20

export type ByteUnit = 'GiB' | 'MiB'

const UNIT_BYTES: Record<ByteUnit, number> = { GiB: GIB, MiB: MIB }

/** 拆成输入框里的数字和单位：够 1 GiB 用 GiB，不够用 MiB；最多 3 位小数。null 是空。 */
export function splitBytes(bytes: number | null): { value: string; unit: ByteUnit } {
  if (bytes === null) return { value: '', unit: 'GiB' }
  const unit: ByteUnit = bytes >= GIB ? 'GiB' : 'MiB'
  return { value: String(Number((bytes / UNIT_BYTES[unit]).toFixed(3))), unit }
}

/** 合回字节数：空是 null；负数、不是数字的算填错 */
export function joinBytes(value: string, unit: ByteUnit): number | null | 'invalid' {
  const text = value.trim()
  if (!text) return null
  const n = Number(text)
  if (!Number.isFinite(n) || n < 0) return 'invalid'
  return Math.round(n * UNIT_BYTES[unit])
}

/** 给人看的字节数：10 GiB、512 MiB */
export function bytesLabel(bytes: number): string {
  const parts = splitBytes(bytes)
  return `${parts.value} ${parts.unit}`
}
