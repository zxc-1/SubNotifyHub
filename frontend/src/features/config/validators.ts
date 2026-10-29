// features/config/validators.ts —— 列表字段的前端校验
// 规则跟随后端：IP 列表用 ipaddress.ip_network(strict=False) 校验（env_codec._is_valid_ip_network_list），
// ID 列表用 int() 解析（env_codec._decode_int_list）。

const OCTET = /^(0|[1-9]\d{0,2})$/

function isIpv4(value: string): boolean {
  const parts = value.split('.')
  return parts.length === 4 && parts.every((p) => OCTET.test(p) && Number(p) <= 255)
}

function isIpv6(value: string): boolean {
  if (!value.includes(':')) return false
  try {
    // 借浏览器的 URL 解析器校验 IPv6 字面量，比手写正则可靠。
    new URL(`http://[${value}]/`)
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

export function isIntToken(raw: string): boolean {
  return /^-?\d+$/.test(String(raw ?? '').trim())
}

// HDHive 自动签到的 Cron：后端 CronSpec.parse 只认 5 段（分 时 日 月 周）。
// 这里只查段数；各段取值保存时由后端校验，无效就保存失败。留空时后端用默认值 5 9 * * *。
export function cronError(raw: string): string {
  const expr = String(raw ?? '').trim()
  if (!expr) return ''
  const n = expr.split(/\s+/).length
  return n === 5 ? '' : `需要 5 段（分 时 日 月 周），现在是 ${n} 段`
}
