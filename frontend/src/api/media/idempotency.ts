// api/media/idempotency.ts —— 原生媒体后端写请求的幂等键
// 后端所有写接口都要 Idempotency-Key（上限 256 字符，分析接口 200），UUID 只有 36 个字符。
// 用局域网 http://IP 打开页面时不是安全上下文，crypto.randomUUID 不存在，
// getRandomValues 在非安全上下文也可用，用它按 RFC 4122 拼出 v4。

export function newIdempotencyKey(): string {
  const crypto = globalThis.crypto
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}
