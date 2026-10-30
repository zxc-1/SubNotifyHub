// features/config/validators.ts —— 列表字段的前端校验
// 规则跟随后端：IP 列表用 ipaddress.ip_network(strict=False) 校验（env_codec._is_valid_ip_network_list），
// ID 列表用 int() 解析（env_codec._decode_int_list）。

const OCTET = /^(0|[1-9]\d{0,2})$/

function isIpv4(value: string): boolean {
  const parts = value.split('.')
  return parts.length === 4 && parts.every((p) => OCTET.test(p) && Number(p) <= 255)
}

function isIpv6(value: string): boolean {
  // Python 接受带 zone 的写法（fe80::1%eth0），浏览器的 URL 解析器不认：先拆掉 zone，zone 不能为空。
  const [addr, zone, extra] = value.split('%')
  if (!addr?.includes(':') || zone === '' || extra !== undefined) return false
  try {
    // 借浏览器的 URL 解析器校验 IPv6 字面量，比手写正则可靠。
    new URL(`http://[${addr}]/`)
    return true
  } catch {
    return false
  }
}

export function isIpOrCidr(raw: string): boolean {
  const value = String(raw ?? '').trim()
  const [addr, prefix, extra] = value.split('/')
  if (!addr || extra !== undefined) return false
  const v4 = isIpv4(addr)
  if (!v4 && !isIpv6(addr)) return false
  if (prefix === undefined) return true
  if (/^\d{1,3}$/.test(prefix)) return Number(prefix) <= (v4 ? 32 : 128)
  // Python 也接受 IPv4 的点分掩码写法，如 192.168.0.0/255.255.255.0。
  return v4 && isIpv4(prefix)
}

// Python int(str)：可带正负号；数字可以是任意文字的十进制数字（全角、阿拉伯-印度数字等）；
// 下划线只能单个夹在数字之间（1_000）；前后可以有空白。
const PY_INT = /^[+-]?\p{Nd}+(?:_\p{Nd}+)*$/u

// Unicode 的十进制数字都是 0–9 连续排列的一段：往前数到这一段的 0，就是它的数值
function digitValue(ch: string): number {
  const code = ch.codePointAt(0) ?? 0
  let zero = code
  while (zero > 0 && /^\p{Nd}$/u.test(String.fromCodePoint(zero - 1)) && code - zero < 9) zero -= 1
  return code - zero
}

/** 按后端 int() 的规则解析一个 ID；不是整数（或超出 JS 安全整数范围）时返回 null */
export function parseIntToken(raw: string): number | null {
  const text = String(raw ?? '').trim()
  if (!PY_INT.test(text)) return null
  const negative = text.startsWith('-')
  let n = 0
  for (const ch of text.replace(/^[+-]/, '').replace(/_/g, '')) n = n * 10 + digitValue(ch)
  if (!Number.isSafeInteger(n)) return null
  // -0 存成 0：和后端 int('-0') 一样，也免得和 0 比较时不相等
  return negative && n !== 0 ? -n : n
}

export function isIntToken(raw: string): boolean {
  return parseIntToken(raw) !== null
}

// HDHive 自动签到的 Cron：后端 CronSpec.parse 只认 5 段（分 时 日 月 周）。
// 这里只查段数；各段取值保存时由后端校验，无效就保存失败。留空时后端用默认值 5 9 * * *。
export function cronError(raw: string): string {
  const expr = String(raw ?? '').trim()
  if (!expr) return ''
  const n = expr.split(/\s+/).length
  return n === 5 ? '' : `需要 5 段（分 时 日 月 周），现在是 ${n} 段`
}
