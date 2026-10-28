// features/config/rapidSourceMeta.ts —— Rapid 配置页的来源品牌、字段文案与状态推导（纯函数）
// 来源与字段清单由后端 GET /api/netdisk-rapid/capabilities 决定；这里只负责展示层映射，
// 未知来源/字段一律回退，不因后端新增来源而失效。

import type { RapidProviderCapability } from '@/features/rapid/types'
import logoAliyun from '@/assets/providers/aliyun.png'
import logoBaidu from '@/assets/providers/baidu.png'
import logoCloud189 from '@/assets/providers/cloud189.png'
import logoGuangya from '@/assets/providers/guangya.png'
import logoPan123 from '@/assets/providers/pan123.png'
import logoPikpak from '@/assets/providers/pikpak.png'
import logoQuark from '@/assets/providers/quark.png'
import logoThunder from '@/assets/providers/thunder.png'
import logoUc from '@/assets/providers/uc.png'

// ============ 品牌图标 ============
// 官方应用图标（App Store / 官网 apple-touch-icon，打包为本地资源，不外链）；
// from 是从图标取的主色，用于卡片微光与计量条；图标加载失败或未知来源回退到字形 + 渐变。

export interface SourceBrand {
  logo: string | null
  glyph: string
  from: string
  to: string
  ink: string
}

const BRANDS: Record<string, { logo: string; glyph: string; from: string; to: string }> = {
  quark: { logo: logoQuark, glyph: '夸', from: '#2766fe', to: '#5b8cff' },
  uc: { logo: logoUc, glyph: 'UC', from: '#ff8224', to: '#ffa75e' },
  baidu: { logo: logoBaidu, glyph: '百', from: '#2f9bf7', to: '#5bd6fe' },
  pan123: { logo: logoPan123, glyph: '123', from: '#4083ff', to: '#79a8ff' },
  cloud189: { logo: logoCloud189, glyph: '天', from: '#41c6ef', to: '#56e0c8' },
  thunder: { logo: logoThunder, glyph: '迅', from: '#2672f5', to: '#5b98ff' },
  pikpak: { logo: logoPikpak, glyph: 'P', from: '#3672ff', to: '#6b97ff' },
  aliyun: { logo: logoAliyun, glyph: '阿', from: '#6e89f6', to: '#a78bfa' },
  guangya: { logo: logoGuangya, glyph: '鸭', from: '#ff7608', to: '#ffa14d' },
}

export function sourceBrand(providerId: string, label: string): SourceBrand {
  const brand = BRANDS[providerId]
  if (brand) return { ...brand, ink: '#ffffff' }
  return {
    logo: null,
    glyph: Array.from(label.trim() || '?')[0],
    from: 'var(--accent)',
    to: 'var(--accent-2)',
    ink: '#ffffff',
  }
}

// ============ 字段 ============

const FIELD_LABELS: Record<string, string> = {
  cookie: '账号 Cookie',
  refresh_token: '刷新令牌',
  access_token: '访问令牌',
  user_id: '用户 ID',
  drive_id: '云盘 ID',
  temp_dir_id: '临时目录 ID',
  temp_dir_path: '临时目录路径',
  auth_protocol: '登录方式',
  client_id: '客户端 ID',
  client_secret: '客户端密钥',
  device_id: '设备 ID',
  captcha_token: '验证令牌',
  captcha_sign: '验证签名',
  captcha_timestamp: '验证时间戳',
  client_version: '客户端版本',
  package_name: '客户端包名',
  user_agent: '客户端标识',
  session_key: '会话密钥',
  session_secret: '会话密钥签名',
}

// 常用登录材料直接展示；其余客户端/验证/临时目录字段收进「高级字段」。
const BASIC_FIELDS = new Set([
  'cookie',
  'access_token',
  'refresh_token',
  'session_key',
  'session_secret',
])

export function fieldLabel(field: string): string {
  return FIELD_LABELS[field] ?? field
}

export function basicFields(fields: readonly string[]): string[] {
  return fields.filter((field) => BASIC_FIELDS.has(field))
}

export function advancedFields(fields: readonly string[]): string[] {
  return fields.filter((field) => !BASIC_FIELDS.has(field))
}

export function isSecretField(field: string): boolean {
  return /cookie|token|secret|sign|session_key/i.test(field)
}

// 卡片副行：该来源需要的登录材料摘要。
export function sourceNeeds(item: RapidProviderCapability): string {
  const basic = basicFields(item.fields)
  const shown = basic.length ? basic : advancedFields(item.fields).slice(0, 2)
  return shown.map(fieldLabel).join(' / ')
}

// ============ 状态 ============
// 「已配置」只表示凭据已加密保存；实际读取能力在浏览分享时才验证，不写成可用/已连接。

export type SourceTone = 'saved' | 'anonymous' | 'idle'

export interface SourceStatus {
  tone: SourceTone
  label: string
}

// 无需凭据即可读取分享的来源（后端文档：123 支持匿名浏览与下载分享）。
const ANONYMOUS_READABLE = new Set(['pan123'])

export function isAnonymousReadable(providerId: string): boolean {
  return ANONYMOUS_READABLE.has(providerId)
}

export function sourceStatus(item: RapidProviderCapability): SourceStatus {
  if (item.configured) return { tone: 'saved', label: '已配置' }
  if (isAnonymousReadable(item.provider_id)) return { tone: 'anonymous', label: '可匿名读取' }
  return { tone: 'idle', label: '未配置' }
}

const SOURCE_GUIDES: Record<string, string> = {
  pan123:
    '无需凭据即可匿名浏览、下载分享。账号令牌只用于核验属于该账号的原分享文件，不绕过他人分享的流量限制。',
  uc: '原分享可匿名读取；直链不可用、需要保存副本时才使用账号 Cookie。',
  baidu:
    'Cookie 下载受限时，可补充账号已有的官方访问／刷新令牌与客户端材料，刷新只请求百度官方接口。',
  pikpak: '可只用独立的设备与验证材料匿名读取分享（见高级字段），无需账号授权。',
}

export function sourceGuide(providerId: string): string {
  return (
    SOURCE_GUIDES[providerId] ??
    '填写该网盘账号已有的登录材料；高级字段只在来源要求时填写，临时目录请使用专用目录。'
  )
}

// ============ 115 目标 ============

export type TargetTone = 'ok' | 'idle' | 'warn' | 'err'

export interface TargetState {
  tone: TargetTone
  label: string
  ready: boolean
}

// 以服务端已保存的 Cookie 为前提（未保存的输入 Rapid 用不到），再叠加 115 页既有的健康检查结果。
export function targetState(savedCookie: unknown, healthStatus: string | undefined): TargetState {
  if (!String(savedCookie ?? '').trim())
    return { tone: 'warn', label: '未配置 Cookie', ready: false }
  if (healthStatus === 'ok') return { tone: 'ok', label: '已连接', ready: true }
  if (healthStatus === 'err') return { tone: 'err', label: '健康检查失败', ready: true }
  return { tone: 'idle', label: 'Cookie 已保存', ready: true }
}

// ============ 时长 ============

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(Number(seconds) || 0))
  const trim = (n: number) => String(Math.round(n * 10) / 10)
  if (s < 60) return `${s} 秒`
  if (s < 3600) return `${trim(s / 60)} 分钟`
  if (s < 86400) return `${trim(s / 3600)} 小时`
  return `${trim(s / 86400)} 天`
}
