// features/config/utils.ts —— 配置编辑相关纯函数

import { serviceForFieldId } from './fieldRegistry'

const PHANTOM_VALUES = new Set(['***', '__SECRET_UNCHANGED__'])

/** 判断字段是否为 phantom（后端返回的"已设置但不展示"占位符） */
export function isPhantom(v: unknown): boolean {
  if (typeof v !== 'string') return false
  const s = v.trim()
  if (PHANTOM_VALUES.has(s)) return true
  if (/^\*+$/.test(s)) return true
  return /^[^\s*]+\*{4,}[^\s*]*$/.test(s)
}

/** 比较两份配置，返回有变化的 key 列表（用于 dirty 计数） */
export function diffKeys(a: Record<string, unknown>, b: Record<string, unknown>): string[] {
  const diffs: string[] = []
  const keys = new Set([...Object.keys(a ?? {}), ...Object.keys(b ?? {})])
  for (const k of keys) {
    const av = a?.[k]
    const bv = b?.[k]
    if (av === bv) continue
    // 当前值仍是后端返回的脱敏占位符时，视为“未改密钥”；
    // 但原始值是脱敏串、当前值是用户新输入的明文时，必须判定为 dirty。
    if (isPhantom(bv) && av != null && (!isPhantom(av) || av === bv)) continue
    if (Array.isArray(av) && Array.isArray(bv) && av.length === bv.length) {
      let same = true
      for (let i = 0; i < av.length; i++) {
        if (av[i] !== bv[i]) {
          same = false
          break
        }
      }
      if (same) continue
    }
    diffs.push(k)
  }
  return diffs
}

/** 字段 id → service（基于 FIELD_REGISTRY） */
export function serviceOf(fieldId: string): string | null {
  return serviceForFieldId(fieldId)
}

export function dirtyByService(
  original: Record<string, unknown>,
  current: Record<string, unknown>,
): Map<string, number> {
  const m = new Map<string, number>()
  for (const k of diffKeys(original, current)) {
    const svc = serviceOf(k)
    if (!svc) continue
    m.set(svc, (m.get(svc) ?? 0) + 1)
  }
  return m
}

/** 将列表字符串（逗号分隔）拆为数组；空白被丢弃 */
export function parseList(s: string): string[] {
  return String(s ?? '')
    .split(/[,\s]+/)
    .map((x) => x.trim())
    .filter(Boolean)
}

export function joinList(arr: string[] | undefined): string {
  if (!Array.isArray(arr)) return ''
  return arr.join(', ')
}

export function relativeTime(ts: number | null | undefined): string {
  if (!ts) return '从未'
  const ms = ts < 1e12 ? ts * 1000 : ts
  const diff = Date.now() - ms
  if (diff < 0) return '稍后'
  const sec = Math.floor(diff / 1000)
  if (sec < 30) return '刚刚'
  if (sec < 60) return `${sec} 秒前`
  const m = Math.floor(sec / 60)
  if (m < 60) return `${m} 分钟前`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h} 小时前`
  const d = Math.floor(h / 24)
  return `${d} 天前`
}
