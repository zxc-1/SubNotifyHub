import { describe, expect, it } from 'vitest'
import {
  advancedFields,
  basicFields,
  fieldLabel,
  formatDuration,
  isSecretField,
  sourceBrand,
  sourceGuide,
  sourceNeeds,
  sourceStatus,
  targetState,
} from '@/features/config/rapidSourceMeta'
import type { RapidProviderCapability } from '@/features/rapid/types'

function source(
  provider_id: string,
  fields: string[],
  configured = false,
): RapidProviderCapability {
  return { provider: `${provider_id}_share`, provider_id, label: provider_id, configured, fields }
}

const NINE = [
  'quark',
  'uc',
  'baidu',
  'pan123',
  'cloud189',
  'thunder',
  'pikpak',
  'aliyun',
  'guangya',
]

describe('rapidSourceMeta', () => {
  it('九个来源都有打包进前端的官方图标与取自图标的主色；未知来源回退到字形 + 强调色', () => {
    const brands = NINE.map((id) => sourceBrand(id, id))
    for (const brand of brands) {
      expect(brand.logo).toMatch(/providers\/[a-z0-9]+\.png/)
      expect(brand.from).toMatch(/^#[0-9a-f]{6}$/)
      expect(brand.glyph.length).toBeGreaterThan(0)
    }
    expect(sourceBrand('quark', '夸克').logo).toContain('quark')
    expect(sourceBrand('pan123', '123云盘').glyph).toBe('123')

    const fallback = sourceBrand('future_pan', '未来网盘')
    expect(fallback.logo).toBeNull()
    expect(fallback.glyph).toBe('未')
    expect(fallback.from).toContain('--accent')
  })

  it('状态只表达凭据是否保存，123 未配置时标为可匿名读取', () => {
    expect(sourceStatus(source('quark', ['cookie'], true))).toEqual({
      tone: 'saved',
      label: '已配置',
    })
    expect(sourceStatus(source('pan123', ['access_token']))).toEqual({
      tone: 'anonymous',
      label: '可匿名读取',
    })
    expect(sourceStatus(source('pan123', ['access_token'], true)).tone).toBe('saved')
    expect(sourceStatus(source('uc', ['cookie']))).toEqual({ tone: 'idle', label: '未配置' })
  })

  it('基础/高级字段分组与中文标签，密钥类字段识别为敏感', () => {
    const fields = ['cookie', 'access_token', 'client_id', 'captcha_sign', 'temp_dir_id']
    expect(basicFields(fields)).toEqual(['cookie', 'access_token'])
    expect(advancedFields(fields)).toEqual(['client_id', 'captcha_sign', 'temp_dir_id'])
    expect(fieldLabel('refresh_token')).toBe('刷新令牌')
    expect(fieldLabel('unknown_field')).toBe('unknown_field')
    for (const f of ['cookie', 'access_token', 'client_secret', 'captcha_sign', 'session_key']) {
      expect(isSecretField(f)).toBe(true)
    }
    for (const f of ['client_id', 'device_id', 'temp_dir_path', 'captcha_timestamp']) {
      expect(isSecretField(f)).toBe(false)
    }
  })

  it('卡片摘要列出基础凭据；无基础字段时列出前两个高级字段', () => {
    expect(
      sourceNeeds(source('baidu', ['cookie', 'access_token', 'refresh_token', 'client_id'])),
    ).toBe('账号 Cookie / 访问令牌 / 刷新令牌')
    expect(sourceNeeds(source('x', ['device_id', 'user_id', 'client_id']))).toBe(
      '设备 ID / 用户 ID',
    )
  })

  it('来源说明按文档如实描述，未单独说明的来源使用通用提示', () => {
    expect(sourceGuide('pan123')).toContain('匿名')
    expect(sourceGuide('uc')).toContain('Cookie')
    expect(sourceGuide('baidu')).toContain('官方')
    expect(sourceGuide('pikpak')).toContain('设备')
    expect(sourceGuide('quark')).toContain('临时目录')
  })

  it('时长按分钟/小时/天展示', () => {
    expect(formatDuration(45)).toBe('45 秒')
    expect(formatDuration(1800)).toBe('30 分钟')
    expect(formatDuration(3600)).toBe('1 小时')
    expect(formatDuration(5400)).toBe('1.5 小时')
    expect(formatDuration(86400)).toBe('1 天')
    expect(formatDuration(172800)).toBe('2 天')
  })

  it('115 目标状态以已保存 Cookie 为前提，叠加既有健康检查结果', () => {
    expect(targetState('', 'ok')).toEqual({ tone: 'warn', label: '未配置 Cookie', ready: false })
    expect(targetState('UID=1****abcd', 'idle')).toEqual({
      tone: 'idle',
      label: 'Cookie 已保存',
      ready: true,
    })
    expect(targetState('UID=1****abcd', 'ok')).toEqual({ tone: 'ok', label: '已连接', ready: true })
    expect(targetState('UID=1****abcd', 'err')).toEqual({
      tone: 'err',
      label: '健康检查失败',
      ready: true,
    })
  })
})
